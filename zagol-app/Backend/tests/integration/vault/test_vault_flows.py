"""S5 integration tests: Postgres + MinIO round-trip, 409 conflict, cascade, and canary."""

from __future__ import annotations

import asyncio
import secrets
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from app.db.session import create_engine
from tests.helpers.vault_client import VaultClient, b64u, b64u_dec
from tests.integration.auth.conftest import Api, csrf
from tests.privacy.canary import Canaries, scan
from tests.privacy.erasure import assert_user_erased, dump_db_text, user_object_keys

pytestmark = pytest.mark.integration


def _new_secret() -> str:
    return b64u(secrets.token_bytes(32))


async def _register_user(c: httpx.AsyncClient) -> uuid.UUID:
    r = await c.post("/api/v1/auth/code/register", json={"secret": _new_secret(), "language": "en"})
    assert r.status_code == 201, r.text
    return uuid.UUID(r.json()["id"])


async def test_vault_integration_roundtrip_concurrent_409_and_canary(api: Api) -> None:
    canaries = Canaries()
    async with api.client() as c:
        uid = await _register_user(c)
        _vc, keybag_payload = VaultClient.create_with_keybag(user_id=uid, pin="246810")
        assert (
            await c.put("/api/v1/me/keybag", json=keybag_payload, headers=csrf(c))
        ).status_code == 200

        # Unlock from server keybag just like browser does on login
        bag = (await c.get("/api/v1/me/keybag")).json()
        unlocked = VaultClient.unlock_from_keybag(uid, bag, "246810")

        title_ct = unlocked.encrypt_title(f"{canaries.message} {canaries.geez}")
        r_case = await c.post(
            "/api/v1/cases",
            json={"title_ct": b64u(title_ct)},
            headers=csrf(c),
        )
        assert r_case.status_code == 201, r_case.text
        case_id = uuid.UUID(r_case.json()["id"])

        now = datetime(2026, 12, 4, 12, 0, 0, tzinfo=UTC)
        secret_body = " ".join(canaries.all().values())
        up1 = unlocked.seal_item(
            case_id=case_id,
            plaintext=secret_body,
            captured_at=now,
            sender=canaries.phone,
            category="sextortion",
            severity="critical",
        )
        r_up1 = await c.post(
            f"/api/v1/cases/{case_id}/items",
            files={"file": ("item1.bin", up1.ciphertext, "application/octet-stream")},
            data={"metadata": up1.metadata_json(expected_seq=0)},
            headers=csrf(c),
        )
        assert r_up1.status_code == 201, r_up1.text

        # Concurrent appends with identical expected_seq=1 -> one wins, one gets 409 seq_conflict
        up2a = unlocked.seal_item(
            case_id=case_id,
            plaintext="Second item A",
            captured_at=now + timedelta(seconds=10),
        )
        up2b = unlocked.seal_item(
            case_id=case_id,
            plaintext="Second item B",
            captured_at=now + timedelta(seconds=11),
        )
        r_a, r_b = await asyncio.gather(
            c.post(
                f"/api/v1/cases/{case_id}/items",
                files={"file": ("a.bin", up2a.ciphertext, "application/octet-stream")},
                data={"metadata": up2a.metadata_json(expected_seq=1)},
                headers=csrf(c),
            ),
            c.post(
                f"/api/v1/cases/{case_id}/items",
                files={"file": ("b.bin", up2b.ciphertext, "application/octet-stream")},
                data={"metadata": up2b.metadata_json(expected_seq=1)},
                headers=csrf(c),
            ),
        )
        assert sorted([r_a.status_code, r_b.status_code]) == [201, 409]

        # Download ciphertext blob & verify chain + Ed25519 receipts
        blob_res = await c.get(f"/api/v1/items/{up1.item_id}/blob")
        assert blob_res.status_code == 200
        assert blob_res.content == up1.ciphertext

        chain_res = await c.get(f"/api/v1/cases/{case_id}/chain")
        assert chain_res.status_code == 200
        verified_chain, receipts_ok = unlocked.verify_chain_response(chain_res.json())
        assert verified_chain.valid is True
        assert receipts_ok is True

        # Canary scan across pg_dump, MinIO blobs, and logs
        engine = create_engine(api.settings.database_url, role=None)
        try:
            db_dump = await dump_db_text(engine)
        finally:
            await engine.dispose()
        keys = await user_object_keys(api.resources.s3, [api.settings.s3_bucket], uid)
        assert len(keys) == 2
        blob_bytes_dump = "\n".join(
            f"{k}: "
            f"{api.resources.s3.get_object(Bucket=api.settings.s3_bucket, Key=k)['Body'].read()!r}"
            for k in keys
        )
        hits = scan(
            {"db": db_dump, "s3": blob_bytes_dump, "logs": api.logs.getvalue()},
            canaries,
        )
        assert hits == [], hits

        # Deleting case removes all MinIO blobs for that case
        assert (await c.delete(f"/api/v1/cases/{case_id}", headers=csrf(c))).status_code == 204
        left_keys = await user_object_keys(api.resources.s3, [api.settings.s3_bucket], uid)
        assert left_keys == []

        # Create another item then DELETE /me -> wipes user, cases, items, receipts, and blobs
        r_case2 = await c.post(
            "/api/v1/cases",
            json={"title_ct": b64u(unlocked.encrypt_title("Second"))},
            headers=csrf(c),
        )
        assert r_case2.status_code == 201
        cid2 = uuid.UUID(r_case2.json()["id"])
        up_last = unlocked.seal_item(case_id=cid2, plaintext="Final", captured_at=now)
        assert (
            await c.post(
                f"/api/v1/cases/{cid2}/items",
                files={"file": ("last.bin", up_last.ciphertext, "application/octet-stream")},
                data={"metadata": up_last.metadata_json()},
                headers=csrf(c),
            )
        ).status_code == 201
        assert (
            await c.request("DELETE", "/api/v1/me", json={"confirm": True}, headers=csrf(c))
        ).status_code == 204

        engine2 = create_engine(api.settings.database_url, role=None)
        try:
            await assert_user_erased(
                engine2, api.resources.s3, [api.settings.s3_bucket, api.settings.s3_id_bucket], uid
            )
        finally:
            await engine2.dispose()


async def test_case_notes_are_ciphertext_only_owner_only_and_outside_the_chain(api: Api) -> None:
    """FR-EVD-9: her notes are stored encrypted, apart from items and the hash chain."""
    canaries = Canaries()
    async with api.client() as c:
        uid = await _register_user(c)
        _vc, keybag_payload = VaultClient.create_with_keybag(user_id=uid, pin="246810")
        assert (
            await c.put("/api/v1/me/keybag", json=keybag_payload, headers=csrf(c))
        ).status_code == 200
        unlocked = VaultClient.unlock_from_keybag(
            uid, (await c.get("/api/v1/me/keybag")).json(), "246810"
        )
        r_case = await c.post(
            "/api/v1/cases",
            json={"title_ct": b64u(unlocked.encrypt_title("Synthetic case"))},
            headers=csrf(c),
        )
        assert r_case.status_code == 201, r_case.text
        case_id = uuid.UUID(r_case.json()["id"])
        chain_before = (await c.get(f"/api/v1/cases/{case_id}/chain")).json()

        empty = await c.get(f"/api/v1/cases/{case_id}/notes")
        assert empty.status_code == 200
        assert empty.json() == {"notes_ct": None, "updated_at": None}

        context = b"case-notes" + case_id.bytes
        notes_ct = unlocked.encrypt_title(
            f"note {canaries.message} {canaries.geez}", context=context
        )
        put = await c.put(
            f"/api/v1/cases/{case_id}/notes", json={"notes_ct": b64u(notes_ct)}, headers=csrf(c)
        )
        assert put.status_code == 200, put.text
        got = (await c.get(f"/api/v1/cases/{case_id}/notes")).json()
        assert got["updated_at"] is not None
        assert unlocked.decrypt_title(b64u_dec(got["notes_ct"]), context=context).startswith(
            "note "
        )

        # Notes never touch the evidence: same chain, same item count.
        assert (await c.get(f"/api/v1/cases/{case_id}/chain")).json() == chain_before
        assert (await c.get(f"/api/v1/cases/{case_id}")).json()["item_count"] == 0

        too_big = await c.put(
            f"/api/v1/cases/{case_id}/notes",
            json={"notes_ct": b64u(b"x" * (64 * 1024 + 1))},
            headers=csrf(c),
        )
        assert too_big.status_code == 422

        engine = create_engine(api.settings.database_url, role=None)
        try:
            db_dump = await dump_db_text(engine)
        finally:
            await engine.dispose()
        assert scan({"db": db_dump, "logs": api.logs.getvalue()}, canaries) == []

        cleared = await c.put(
            f"/api/v1/cases/{case_id}/notes", json={"notes_ct": None}, headers=csrf(c)
        )
        assert cleared.json() == {"notes_ct": None, "updated_at": None}

    async with api.client() as other:
        await _register_user(other)
        assert (await other.get(f"/api/v1/cases/{case_id}/notes")).status_code == 404
        assert (
            await other.put(
                f"/api/v1/cases/{case_id}/notes", json={"notes_ct": None}, headers=csrf(other)
            )
        ).status_code == 404

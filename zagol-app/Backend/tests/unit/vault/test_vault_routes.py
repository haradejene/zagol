"""S5 HTTP route tests for cases, encrypted items, hash chain verification, receipts, and blobs."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import httpx
from fastapi import FastAPI
from pydantic import SecretStr

from app.core.settings import Settings
from app.main import create_app
from tests.helpers.vault_client import VaultClient, b64u
from tests.helpers.vault_fakes import InMemoryS3, VaultMemoryStore, install_vault_fakes


def _vault_app(
    *, max_body_bytes: int = 2048, vault_item_max_bytes: int = 65_536
) -> tuple[FastAPI, VaultMemoryStore, InMemoryS3, dict[str, uuid.UUID | None]]:
    cfg = Settings(
        app_env="test",
        readiness_timeout_s=0.2,
        max_body_bytes=max_body_bytes,
        vault_item_max_bytes=vault_item_max_bytes,
        secret_key=SecretStr("test-secret-key-at-least-32-bytes-long"),
    )
    app = create_app(cfg)
    store, s3, active = install_vault_fakes(app, bucket=cfg.s3_bucket)
    return app, store, s3, active


async def test_vault_requires_auth_and_enforces_tier1() -> None:
    app, _, _, _ = _vault_app()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as c:
        r = await c.get("/api/v1/cases")
        assert r.status_code == 401
        assert r.json()["code"] == "unauthenticated"

        r_post = await c.post("/api/v1/cases", json={"title_ct": b64u(b"x" * 24)})
        assert r_post.status_code == 401


async def test_vault_case_and_item_full_roundtrip_and_isolation() -> None:
    app, store, s3, active = _vault_app()
    owner_id = uuid.uuid4()
    other_id = uuid.uuid4()
    active["user_id"] = owner_id
    vc = VaultClient(user_id=owner_id)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as c:
        # Create case with encrypted title
        title_ct = vc.encrypt_title("Evidence Against Stalker")
        r_case = await c.post("/api/v1/cases", json={"title_ct": b64u(title_ct)})
        assert r_case.status_code == 201, r_case.text
        case_json = r_case.json()
        case_id = uuid.UUID(case_json["id"])
        assert case_json["next_seq"] == 1
        assert case_json["item_count"] == 0

        # Upload 3 encrypted items
        t0 = datetime(2026, 12, 4, 9, 0, 0, tzinfo=UTC)
        uploads = []
        for idx, (sev, cat, body) in enumerate(
            [
                ("medium", "harassment", "First harassing text"),
                ("high", "stalking", "I saw you leave work"),
                ("critical", "sextortion", "Send 5000 birr or I post photos"),
            ]
        ):
            up = vc.seal_item(
                case_id=case_id,
                plaintext=body,
                captured_at=t0 + timedelta(minutes=idx * 5),
                sender="@synthetic_sender",
                category=cat,
                severity=sev,
                reason_codes=["VIOLENCE_THREAT"] if sev == "critical" else [],
            )
            uploads.append((up, body))
            r_up = await c.post(
                f"/api/v1/cases/{case_id}/items",
                files={"file": ("blob.bin", up.ciphertext, "application/octet-stream")},
                data={"metadata": up.metadata_json(expected_seq=idx)},
            )
            assert r_up.status_code == 201, r_up.text
            created = r_up.json()
            assert created["item"]["seq"] == idx + 1
            assert created["receipt"]["seq"] == idx + 1

        # Concurrent/stale expected_seq gets 409 seq_conflict
        stale = vc.seal_item(case_id=case_id, plaintext="stale", captured_at=t0)
        r_conflict = await c.post(
            f"/api/v1/cases/{case_id}/items",
            files={"file": ("blob.bin", stale.ciphertext, "application/octet-stream")},
            data={"metadata": stale.metadata_json(expected_seq=1)},
        )
        assert r_conflict.status_code == 409
        assert r_conflict.json()["code"] == "seq_conflict"

        # List & filter items
        r_list = await c.get(f"/api/v1/cases/{case_id}/items", params={"severity": "critical"})
        assert r_list.status_code == 200
        assert len(r_list.json()) == 1
        assert r_list.json()[0]["severity"] == "critical"

        # Blob download returns ciphertext only, decrypts & verifies hash locally
        item_meta = (await c.get(f"/api/v1/cases/{case_id}/items")).json()
        assert len(item_meta) == 3
        for meta, (up, expected_text) in zip(item_meta, uploads, strict=True):
            r_blob = await c.get(f"/api/v1/items/{meta['id']}/blob")
            assert r_blob.status_code == 200
            assert r_blob.headers["cache-control"] == "no-store"
            assert r_blob.content == up.ciphertext
            assert expected_text.encode("utf-8") not in r_blob.content

            _, plain_bytes, sender_plain = vc.unseal_item(
                case_id=case_id,
                item_id=uuid.UUID(meta["id"]),
                wrapped_item_key=up.wrapped_item_key,
                ciphertext=r_blob.content,
                expected_item_hash=meta["item_hash"],
                sender_ct=up.sender_ct,
            )
            assert plain_bytes.decode("utf-8") == expected_text
            assert sender_plain == "@synthetic_sender"

        # Chain + receipts verify independently
        r_chain = await c.get(f"/api/v1/cases/{case_id}/chain")
        assert r_chain.status_code == 200
        chain_json = r_chain.json()
        assert chain_json["chain_valid"] is True
        assert chain_json["broken_seq"] is None
        chain_res, receipts_ok = vc.verify_chain_response(chain_json)
        assert chain_res.valid is True
        assert receipts_ok is True

        # Another user cannot read/modify/delete owner's case or items
        other_headers = {"x-test-user-id": str(other_id)}
        assert (await c.get(f"/api/v1/cases/{case_id}", headers=other_headers)).status_code == 404
        assert (
            await c.get(f"/api/v1/cases/{case_id}/chain", headers=other_headers)
        ).status_code == 404
        assert (
            await c.get(f"/api/v1/items/{item_meta[0]['id']}/blob", headers=other_headers)
        ).status_code == 404
        assert (
            await c.delete(f"/api/v1/items/{item_meta[0]['id']}", headers=other_headers)
        ).status_code == 404
        assert (
            await c.delete(f"/api/v1/cases/{case_id}", headers=other_headers)
        ).status_code == 404

        # Patch case title/status
        new_title_ct = vc.encrypt_title("Renamed Case")
        r_patch = await c.patch(
            f"/api/v1/cases/{case_id}",
            json={"title_ct": b64u(new_title_ct), "status": "archived"},
        )
        assert r_patch.status_code == 200
        assert r_patch.json()["status"] == "archived"

        # Delete middle item -> blob removed immediately and chain check reports broken_seq=2
        mid_id = item_meta[1]["id"]
        assert (await c.delete(f"/api/v1/items/{mid_id}")).status_code == 204
        assert (await c.get(f"/api/v1/items/{mid_id}/blob")).status_code == 404
        r_chain_after_rm = await c.get(f"/api/v1/cases/{case_id}/chain")
        assert r_chain_after_rm.json()["chain_valid"] is False
        assert r_chain_after_rm.json()["broken_seq"] == 2

        # Delete whole case -> remaining blobs, items, and receipts removed
        assert len(s3.all_bytes()) == 2
        assert (await c.delete(f"/api/v1/cases/{case_id}")).status_code == 204
        assert s3.all_bytes() == []
        assert store.cases == {}
        assert store.items == {}
        assert store.receipts == {}


async def test_vault_route_body_limits_and_storage_rollback() -> None:
    app, store, s3, active = _vault_app(max_body_bytes=1024, vault_item_max_bytes=8192)
    uid = uuid.uuid4()
    active["user_id"] = uid
    vc = VaultClient(user_id=uid)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as c:
        r_case = await c.post("/api/v1/cases", json={"title_ct": b64u(vc.encrypt_title("Size"))})
        assert r_case.status_code == 201
        case_id = uuid.UUID(r_case.json()["id"])

        # Upload > global max_body_bytes (1024B) succeeds because /cases/{id}/items allows 8192B
        up = vc.seal_item(case_id=case_id, plaintext="A" * 2048, captured_at=datetime.now(UTC))
        r_ok = await c.post(
            f"/api/v1/cases/{case_id}/items",
            files={"file": ("blob.bin", up.ciphertext, "application/octet-stream")},
            data={"metadata": up.metadata_json()},
        )
        assert r_ok.status_code == 201

        # Upload > vault_item_max_bytes (8192B) rejected with 413
        big_up = vc.seal_item(
            case_id=case_id, plaintext="B" * 10_000, captured_at=datetime.now(UTC)
        )
        r_big = await c.post(
            f"/api/v1/cases/{case_id}/items",
            files={"file": ("blob.bin", big_up.ciphertext, "application/octet-stream")},
            data={"metadata": big_up.metadata_json()},
        )
        assert r_big.status_code == 413

        # S3 delete failure on delete_case leaves case & DB intact and returns 503
        s3.fail_next_delete = True
        r_fail = await c.delete(f"/api/v1/cases/{case_id}")
        assert r_fail.status_code == 503
        assert len(store.cases) == 1
        assert len(s3.all_bytes()) == 1

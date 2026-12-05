"""S13 integration (Postgres, Redis, MinIO; fake LLM). Synthetic data only.

Done-when matrix (Prompt 16):
- an advocate cannot read cases not shared with their org (cross-org 403/404, drafts hidden);
- anonymous cases never reveal identity in any admin response (every field checked);
- withdrawn cases disappear (inbox, case, blobs, payloads, thread);
- AI endpoints return 402/403 without a suitable subscription;
- an audit row exists for each sensitive action, with no content;
- admin 2FA is enforced (no MFA -> 403, wrong/replayed code -> 401).
"""

from __future__ import annotations

import base64
import io
import json
import re
import secrets
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from pydantic import SecretStr
from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import AsyncEngine

from app.advocate.sharing import owner_ref
from app.ai.llm import FakeClient, LLMGateway, LLMTimeoutError
from app.auth import totp
from app.auth.tokens import pepper_bytes
from app.core.logging import configure_logging
from app.core.settings import Settings
from app.db.models import AuditLog, OrgMember, SharedPayload, Subscription, SuperAdmin
from app.db.session import create_engine
from app.main import create_app
from app.vault.crypto import (
    aead_decrypt,
    aead_encrypt,
    generate_x25519_keypair,
    seal_to_public_key,
    unseal_with_keypair,
)
from tests.helpers.vault_client import VaultClient, b64u
from tests.integration.auth.conftest import csrf

pytestmark = pytest.mark.integration
PIN = "246810"
SHARE_AAD = b"zagol-share-aad-v1:"  # client convention: AAD binds the shared item id
SECRET_NAME = "Abebech Synthetic"  # a fictional name that must never reach the LLM when anonymous


def _b64d(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def fake_llm_handler(system: str, user: str, schema: dict[str, Any], *_: Any) -> dict[str, Any]:
    if "case triage assistant" in system:
        return {
            "severity": "medium",
            "reason": "Repeated threats to share private images. A human should review.",
            "key_item_refs": re.findall(r'<item ref="([^"]+)"', user)[:1],
            "risk_band": "elevated",
            "suggested_action_ids": ["safety_check_in", "invented_procedure"],
            "referral_types": ["legal_aid"],
            "needs_urgent_attention": False,
        }
    if "case summaries" in system:
        return {
            "problem": "Threats received.",
            "key_evidence": ["Item 1"],
            "situation": "Not stated.",
        }
    if "suggest next steps" in system:
        return {"action_ids": ["preserve_evidence_pack"], "referral_types": ["helpline"]}
    if "draft reports" in system:
        return {
            "facts": ["She received threatening messages."],
            "timeline": [{"when": "[CONFIRM]", "what": "First message received."}],
            "evidence_notes": {},
            "requested_action": "Please advise on next steps.",
        }
    if "translate case material" in system:
        body = user.split("<text>\n", 1)[1].rsplit("\n</text>", 1)[0]
        return {"translation": body, "uncertain_terms": []}
    raise AssertionError("unexpected prompt")


@dataclass
class AdvApi:
    app: FastAPI
    settings: Settings
    engine: AsyncEngine
    llm: FakeClient
    logs: io.StringIO

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app),
            base_url="http://test",
            headers={"user-agent": f"Mozilla/5.0 synthetic {secrets.token_hex(4)}"},
        )


@pytest.fixture
async def api(db_url: str) -> AsyncIterator[AdvApi]:
    settings = Settings(
        app_env="test",
        database_url=db_url,
        secret_key=SecretStr(secrets.token_urlsafe(32)),
        hmac_pepper=SecretStr(secrets.token_urlsafe(32)),
        argon2_profile="min",
    )
    app = create_app(settings)
    logs = io.StringIO()
    configure_logging("DEBUG", stream=logs)
    fake = FakeClient(handler=fake_llm_handler)
    engine = create_engine(db_url, role=None)
    async with app.router.lifespan_context(app):
        app.state.llm = LLMGateway(fake, enabled=True)
        yield AdvApi(app, settings, engine, fake, logs)
    await engine.dispose()


async def _register(c: httpx.AsyncClient) -> uuid.UUID:
    r = await c.post(
        "/api/v1/auth/code/register",
        json={"secret": b64u(secrets.token_bytes(32)), "language": "en"},
    )
    assert r.status_code == 201, r.text
    return uuid.UUID(r.json()["id"])


async def _mfa(c: httpx.AsyncClient) -> str:
    r = await c.post("/api/v1/admin/mfa/enroll", headers=csrf(c))
    assert r.status_code == 200, r.text
    secret = r.json()["secret"]
    r = await c.post("/api/v1/admin/mfa/verify", json={"code": totp.totp(secret)}, headers=csrf(c))
    assert r.status_code == 200, r.text
    return secret


@dataclass
class Admin:
    client: httpx.AsyncClient
    user_id: uuid.UUID
    pk: bytes = b""
    sk: bytes = b""
    member_id: uuid.UUID | None = None


@dataclass
class World:
    sa: Admin
    org_a: uuid.UUID
    org_b: uuid.UUID
    mgr_a: Admin
    adv_a: Admin
    mgr_b: Admin
    clients: list[httpx.AsyncClient] = field(default_factory=list)


async def _key(adm: Admin, org: uuid.UUID) -> None:
    adm.pk, adm.sk = generate_x25519_keypair()
    r = await adm.client.put(
        f"/api/v1/admin/orgs/{org}/members/me/public-key",
        json={"public_key": b64u(adm.pk)},
        headers=csrf(adm.client),
    )
    assert r.status_code == 200, r.text
    adm.member_id = uuid.UUID(r.json()["id"])


async def _world(api: AdvApi) -> World:
    clients = [api.client() for _ in range(4)]
    sa_c, ma, aa, mb = clients
    sa = Admin(sa_c, await _register(sa_c))
    async with api.engine.begin() as conn:
        await conn.execute(SuperAdmin.__table__.insert().values(user_id=sa.user_id))
    await _mfa(sa_c)
    mgr_a, adv_a, mgr_b = (
        Admin(ma, await _register(ma)),
        Admin(aa, await _register(aa)),
        Admin(mb, await _register(mb)),
    )
    orgs = []
    for name, mgr in (("Synthetic Org A", mgr_a), ("Synthetic Org B", mgr_b)):
        r = await sa_c.post(
            "/api/v1/superadmin/orgs",
            json={"name": name, "manager_user_id": str(mgr.user_id)},
            headers=csrf(sa_c),
        )
        assert r.status_code == 201, r.text
        orgs.append(uuid.UUID(r.json()["id"]))
    org_a, org_b = orgs
    await _mfa(ma)
    r = await ma.post(
        f"/api/v1/admin/orgs/{org_a}/members",
        json={"user_id": str(adv_a.user_id), "role": "advocate"},
        headers=csrf(ma),
    )
    assert r.status_code == 201, r.text
    await _mfa(aa)
    await _mfa(mb)
    await _key(mgr_a, org_a)
    await _key(adv_a, org_a)
    await _key(mgr_b, org_b)
    return World(sa, org_a, org_b, mgr_a, adv_a, mgr_b, clients)


@dataclass
class Her:
    client: httpx.AsyncClient
    user_id: uuid.UUID
    vc: VaultClient
    case_id: uuid.UUID
    item_ids: list[uuid.UUID]
    contents: list[bytes]


async def _her(api: AdvApi, n_items: int = 2) -> Her:
    c = api.client()
    uid = await _register(c)
    _vc, bag = VaultClient.create_with_keybag(user_id=uid, pin=PIN)
    assert (await c.put("/api/v1/me/keybag", json=bag, headers=csrf(c))).status_code == 200
    vc = VaultClient.unlock_from_keybag(uid, (await c.get("/api/v1/me/keybag")).json(), PIN)
    r = await c.post(
        "/api/v1/cases", json={"title_ct": b64u(vc.encrypt_title("synthetic case"))},
        headers=csrf(c),
    )  # fmt: skip
    case_id = uuid.UUID(r.json()["id"])
    ids, contents = [], []
    now = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
    for i in range(n_items):
        plain = f"synthetic threat {i}: pay or {SECRET_NAME} photos go online"
        up = vc.seal_item(case_id=case_id, plaintext=plain, captured_at=now + timedelta(hours=i))
        r = await c.post(
            f"/api/v1/cases/{case_id}/items",
            files={"file": ("x.bin", up.ciphertext, "application/octet-stream")},
            data={"metadata": up.metadata_json(expected_seq=i)},
            headers=csrf(c),
        )
        assert r.status_code == 201, r.text
        ids.append(up.item_id)
        contents.append(plain.encode())
    return Her(c, uid, vc, case_id, ids, contents)


@dataclass
class Shared:
    id: uuid.UUID
    case_code: str
    item_ids: list[uuid.UUID]
    thread_pk: bytes
    thread_sk: bytes


async def _share(
    her: Her,
    org: uuid.UUID,
    *,
    mode: str = "anonymous",
    allow_referral: bool = False,
    submit: bool = True,
) -> Shared:
    c = her.client
    r = await c.get("/api/v1/share/preview", params={"org_id": str(org), "mode": mode,
                                                      "items": len(her.contents)})  # fmt: skip
    assert r.status_code == 200, r.text
    recipients = r.json()["recipients"]
    tpk, tsk = generate_x25519_keypair()
    keys = [secrets.token_bytes(32) for _ in her.contents]
    body = {
        "org_id": str(org),
        "case_id": str(her.case_id),
        "mode": mode,
        "allow_referral": allow_referral,
        "consent": True,
        "thread_public_key": b64u(tpk),
        "thread_key_wrapped": b64u(seal_to_public_key(tsk, her.vc.public_key)),
        "items": [
            {
                "ref": i,
                "size_bytes": len(content) + 40,
                "mime": "text/plain",
                "captured_at": "2026-12-04T12:00:00Z",
                "category": "threat",
                "severity": "high",
                "reason_codes": ["PAYMENT_DEMAND"],
                "item_hash": "ab" * 32,
                "wrapped_keys": {
                    x["member_id"]: b64u(seal_to_public_key(keys[i], _b64d(x["public_key"])))
                    for x in recipients
                },
            }
            for i, content in enumerate(her.contents)
        ],
    }
    r = await c.post("/api/v1/share", json=body, headers=csrf(c))
    assert r.status_code == 201, r.text
    draft = r.json()
    ids = []
    for it in draft["items"]:
        iid = uuid.UUID(it["id"])
        blob = aead_encrypt(her.contents[it["ref"]], aad=SHARE_AAD + iid.bytes, key=keys[it["ref"]])
        assert len(blob) == body["items"][it["ref"]]["size_bytes"]
        r = await c.put(
            it["upload_path"], content=blob,
            headers={**csrf(c), "content-type": "application/octet-stream"},
        )  # fmt: skip
        assert r.status_code == 204, r.text
        ids.append(iid)
    if submit:
        r = await c.post(f"/api/v1/share/{draft['id']}/submit", headers=csrf(c))
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "received"
    return Shared(uuid.UUID(draft["id"]), draft["case_code"], ids, tpk, tsk)


async def _close(*clients: httpx.AsyncClient) -> None:
    for c in clients:
        await c.aclose()


def _walk(obj: Any, out: list[str]) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            out.append(str(k))
            _walk(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _walk(v, out)
    else:
        out.append(str(obj))


def _ai_body(case_id: uuid.UUID, refs: list[uuid.UUID], text_: str) -> dict[str, Any]:
    return {
        "case_id": str(case_id),
        "texts": [{"ref": str(r), "text": text_} for r in refs],
        "names_to_hide": [SECRET_NAME],
    }


ADMIN_CASE_FIELDS = {
    "id", "case_code", "mode", "status", "allow_referral", "severity", "risk_band", "action_ids",
    "triaged_at", "shared_at", "status_changed_at", "thread_public_key", "my_member_id",
    "recipients", "items", "referrals",
}  # fmt: skip
ADMIN_ITEM_FIELDS = {
    "id", "kind", "mime", "size_bytes", "captured_at", "category", "severity", "reason_codes",
    "item_hash", "wrapped_key",
}  # fmt: skip


# ---------------------------------------------------------------- the main flow


async def test_anonymous_share_flow_scope_identity_audit_and_withdraw(api: AdvApi) -> None:
    w = await _world(api)
    her = await _her(api)
    adv, org = w.adv_a.client, w.org_a
    base = f"/api/v1/admin/orgs/{org}"
    try:
        # Pro plan so the preview mentions AI triage (G11).
        r = await w.sa.client.post(
            f"/api/v1/superadmin/orgs/{org}/subscription/activate",
            json={"plan": "pro", "months": 1}, headers=csrf(w.sa.client),
        )  # fmt: skip
        assert r.status_code == 200, r.text
        r = await her.client.get("/api/v1/share/preview",
                                 params={"org_id": str(org), "mode": "anonymous"})  # fmt: skip
        prev = r.json()
        assert prev["ai_enabled"] is True
        assert any("AI tools" in line for line in prev["lines"])
        assert any("does not report anything to the police" in line for line in prev["lines"])
        assert len(prev["recipients"]) == 2

        # A draft is invisible to the org until she submits.
        shared = await _share(her, org, submit=False)
        assert (await adv.get(f"{base}/inbox")).json() == []
        assert (await adv.get(f"{base}/cases/{shared.id}")).status_code == 404
        r = await her.client.post(f"/api/v1/share/{shared.id}/submit", headers=csrf(her.client))
        assert r.status_code == 200, r.text

        responses: list[Any] = []
        inbox = (await adv.get(f"{base}/inbox")).json()
        responses.append(inbox)
        assert [e["case_code"] for e in inbox] == [shared.case_code]
        case = (await adv.get(f"{base}/cases/{shared.id}")).json()
        responses.append(case)
        assert set(case) == ADMIN_CASE_FIELDS
        assert all(set(i) == ADMIN_ITEM_FIELDS for i in case["items"])
        assert case["mode"] == "anonymous"

        # The advocate decrypts each item with their own key (zero-knowledge server).
        for item in case["items"]:
            key = unseal_with_keypair(
                _b64d(item["wrapped_key"]), public_key=w.adv_a.pk, private_key=w.adv_a.sk
            )
            blob = await adv.get(f"{base}/cases/{shared.id}/items/{item['id']}/blob")
            assert blob.status_code == 200
            plain = aead_decrypt(blob.content, aad=SHARE_AAD + uuid.UUID(item["id"]).bytes,
                                 key=key)  # fmt: skip
            assert plain in her.contents

        # Cross-org: org B's manager can neither use org A's path nor see it under org B.
        mb = w.mgr_b.client
        assert (await mb.get(f"{base}/cases/{shared.id}")).status_code == 403
        assert (await mb.get(f"{base}/inbox")).status_code == 403
        assert (await mb.get(f"/api/v1/admin/orgs/{w.org_b}/cases/{shared.id}")).status_code == 404
        assert (await mb.get(f"/api/v1/admin/orgs/{w.org_b}/inbox")).json() == []
        assert (
            await mb.get(
                f"/api/v1/admin/orgs/{w.org_b}/cases/{shared.id}/items/{shared.item_ids[0]}/blob"
            )
        ).status_code == 404

        # Thread: advocate -> her (case code only), her -> advocate.
        recips = case["recipients"]
        mkey = secrets.token_bytes(32)
        msg = aead_encrypt(b"synthetic reply from advocate", aad=b"thread", key=mkey)
        wrapped = {x["member_id"]: b64u(seal_to_public_key(mkey, _b64d(x["public_key"])))
                   for x in recips}  # fmt: skip
        wrapped["survivor"] = b64u(seal_to_public_key(mkey, _b64d(case["thread_public_key"])))
        r = await adv.post(f"{base}/cases/{shared.id}/thread",
                           json={"body_ct": b64u(msg), "wrapped_keys": wrapped},
                           headers=csrf(adv))  # fmt: skip
        assert r.status_code == 201, r.text
        mine = (await her.client.get(f"/api/v1/share/{shared.id}")).json()
        tsk = unseal_with_keypair(
            _b64d(mine["thread_key_wrapped"]),
            public_key=her.vc.public_key,
            private_key=her.vc.private_key,
        )
        thread = (await her.client.get(f"/api/v1/share/{shared.id}/thread")).json()
        k = unseal_with_keypair(_b64d(thread["messages"][0]["wrapped_key"]),
                                public_key=shared.thread_pk, private_key=tsk)  # fmt: skip
        assert aead_decrypt(_b64d(thread["messages"][0]["body_ct"]), aad=b"thread", key=k) == (
            b"synthetic reply from advocate"
        )
        hkey = secrets.token_bytes(32)
        hw = {x["member_id"]: b64u(seal_to_public_key(hkey, _b64d(x["public_key"])))
              for x in thread["recipients"]}  # fmt: skip
        hw["survivor"] = b64u(seal_to_public_key(hkey, shared.thread_pk))
        r = await her.client.post(
            f"/api/v1/share/{shared.id}/thread",
            json={"body_ct": b64u(aead_encrypt(b"synthetic thanks", aad=b"thread", key=hkey)),
                  "wrapped_keys": hw},
            headers=csrf(her.client),
        )  # fmt: skip
        assert r.status_code == 201, r.text
        at = (await adv.get(f"{base}/cases/{shared.id}/thread")).json()
        responses.append(at)
        assert at["case_code"] == shared.case_code
        assert [m["sender"] for m in at["messages"]] == ["advocate", "survivor"]

        # Status, notes, triage decision, referral without consent.
        r = await adv.patch(f"{base}/cases/{shared.id}/status", json={"status": "in_progress"},
                            headers=csrf(adv))  # fmt: skip
        responses.append(r.json())
        assert r.json()["status"] == "in_progress"
        assert (await her.client.get("/api/v1/share")).json()[0]["status"] == "in_progress"
        nkey = secrets.token_bytes(32)
        r = await adv.post(
            f"{base}/cases/{shared.id}/notes",
            json={"body_ct": b64u(aead_encrypt(b"synthetic note", aad=b"note", key=nkey)),
                  "wrapped_keys": {str(w.adv_a.member_id):
                                   b64u(seal_to_public_key(nkey, w.adv_a.pk))}},
            headers=csrf(adv),
        )  # fmt: skip
        assert r.status_code == 201, r.text
        responses.append((await adv.get(f"{base}/cases/{shared.id}/notes")).json())
        r = await adv.put(
            f"{base}/cases/{shared.id}/triage",
            json={"severity": "high", "risk_band": "high", "action_ids": ["safety_check_in"]},
            headers=csrf(adv),
        )  # fmt: skip
        assert r.status_code == 200, r.text
        responses.append(r.json())
        bad = await adv.put(
            f"{base}/cases/{shared.id}/triage",
            json={"severity": "high", "risk_band": "high", "action_ids": ["made_up"]},
            headers=csrf(adv),
        )  # fmt: skip
        assert bad.status_code == 422
        r = await adv.post(f"{base}/cases/{shared.id}/refer", json={"referral_id": "ewla"},
                           headers=csrf(adv))  # fmt: skip
        assert r.status_code == 403
        assert r.json()["code"] == "referral_not_consented"
        responses.append((await adv.get(f"{base}/referrals")).json())

        # AI (Pro): anonymous -> the hidden name and her identifiers never reach the model.
        texts = [f"{SECRET_NAME} call +251911223344 or else" for _ in shared.item_ids]
        r = await adv.post(f"{base}/ai/triage",
                           json=_ai_body(shared.id, shared.item_ids, texts[0]),
                           headers=csrf(adv))  # fmt: skip
        assert r.status_code == 200, r.text
        tri = r.json()
        responses.append(tri)
        assert tri["suggestion"] is True
        assert "AI can be wrong" in tri["label"]
        assert tri["redacted"] is True
        assert tri["severity"] == "high"  # never below item metadata (prefer false alarms)
        assert [a["id"] for a in tri["actions"]] == ["safety_check_in"]  # invented id dropped
        assert {o["id"] for o in tri["referral_options"]} == {"ewla", "gbv-helpline-7711"}
        for path, extra in (
            ("summarize", {"lang": "en"}),
            ("actions", {}),
            ("draft-report", {"lang": "en", "audience": "legal_aid"}),
        ):
            r = await adv.post(f"{base}/ai/{path}",
                               json={**_ai_body(shared.id, shared.item_ids, texts[0]), **extra},
                               headers=csrf(adv))  # fmt: skip
            assert r.status_code == 200, (path, r.text)
            assert r.json()["suggestion"] is True
            responses.append(r.json())
        report = responses[-1]
        assert report["draft"] is True
        assert report["confirm_count"] >= 1
        assert {e["sha256"] for e in report["evidence"]} == {"ab" * 32}
        r = await adv.post(
            f"{base}/ai/translate",
            json={"case_id": str(shared.id), "text": f"{SECRET_NAME} wrote this",
                  "target_lang": "am", "names_to_hide": [SECRET_NAME]},
            headers=csrf(adv),
        )  # fmt: skip
        assert r.status_code == 200, r.text
        assert r.json()["needs_native_review"] is True
        assert SECRET_NAME in r.json()["translation"]  # restored in memory for the advocate
        sent = " ".join(c.user + c.system for c in api.llm.recorded_calls)
        assert api.llm.recorded_calls
        assert SECRET_NAME not in sent
        assert "+251911223344" not in sent
        assert str(her.user_id) not in sent

        audit_rows = (await w.mgr_a.client.get(f"{base}/audit?limit=500")).json()
        responses.append(audit_rows)
        assert (await adv.get(f"{base}/audit")).status_code == 403  # managers only

        # Identity: no admin response carries anything that identifies her (every field).
        me = (await her.client.get("/api/v1/me")).json()
        async with api.engine.connect() as conn:
            ref = (
                await conn.execute(
                    text("SELECT owner_ref FROM shared_cases WHERE id = :i"), {"i": shared.id}
                )
            ).scalar_one()
        assert bytes(ref) == owner_ref(pepper_bytes(api.settings), org, her.user_id)
        forbidden = {
            str(her.user_id), str(her.case_id), me["pseudonym"], b64u(her.vc.public_key),
            bytes(ref).hex(), b64u(bytes(ref)), *(str(i) for i in her.item_ids),
            mine["thread_key_wrapped"],
        }  # fmt: skip
        strings: list[str] = []
        _walk(responses, strings)
        blob_text = json.dumps(responses)
        for value in forbidden:
            assert value not in blob_text, "identity leaked into an admin response"
        assert not any(s in forbidden for s in strings)
        assert all(r["actor_id"] is None for r in audit_rows if r["actor_kind"] == "user")

        # Audit: one row per sensitive action, no content anywhere in audit_logs.
        actions = {r["action"] for r in audit_rows}
        for expected in (
            "share.submitted", "admin.inbox.read", "admin.case.read", "admin.item.export",
            "admin.thread.read", "admin.thread.posted", "admin.case.status", "admin.note.added",
            "admin.notes.read", "admin.case.triage", "admin.case.refer_denied", "admin.ai.triage",
            "admin.ai.summarize", "admin.ai.actions", "admin.ai.draft_report",
            "admin.ai.translate", "admin.member.added", "admin.member.key_set",
            "superadmin.org.created", "superadmin.subscription.activated",
        ):  # fmt: skip
            assert expected in actions, expected
        async with api.engine.connect() as conn:
            dump = " ".join(
                json.dumps(m) for m in (await conn.execute(select(AuditLog.meta))).scalars()
            )
            mfa_rows = (await conn.execute(select(func.count()).select_from(AuditLog).where(
                AuditLog.action == "admin.mfa.verify"))).scalar_one()  # fmt: skip
        assert mfa_rows == 4  # super admin, two managers, one advocate
        for needle in ("synthetic", SECRET_NAME, "+251911223344", "threat"):
            assert needle not in dump

        # Withdraw: everything the org could read disappears.
        r = await her.client.post(f"/api/v1/share/{shared.id}/withdraw", headers=csrf(her.client))
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "withdrawn"
        assert (await adv.get(f"{base}/inbox")).json() == []
        assert (await adv.get(f"{base}/cases/{shared.id}")).status_code == 404
        assert (await adv.get(f"{base}/cases/{shared.id}/thread")).status_code == 404
        assert (
            await adv.get(f"{base}/cases/{shared.id}/items/{shared.item_ids[0]}/blob")
        ).status_code == 404
        r = await adv.post(
            f"{base}/ai/triage", json=_ai_body(shared.id, shared.item_ids, "x"), headers=csrf(adv)
        )
        assert r.status_code == 404
        async with api.engine.connect() as conn:
            for tbl in ("shared_payloads", "shared_items", "case_messages", "case_notes"):
                n = (await conn.execute(text(
                    f"SELECT count(*) FROM {tbl} WHERE shared_case_id = :i"),  # noqa: S608
                    {"i": shared.id})).scalar_one()  # fmt: skip
                assert n == 0, tbl
        s3 = api.app.state.resources.s3
        listed = s3.list_objects_v2(
            Bucket=api.settings.s3_bucket, Prefix=f"u/{her.user_id}/shared/{shared.id}/"
        )
        assert listed.get("KeyCount", 0) == 0
        actions = {r["action"] for r in (await w.mgr_a.client.get(f"{base}/audit")).json()}
        assert "share.withdrawn" in actions
        assert SECRET_NAME not in api.logs.getvalue()
    finally:
        await _close(*w.clients, her.client)


# ---------------------------------------------------------------- MFA


async def test_admin_mfa_is_enforced(api: AdvApi) -> None:
    sa_c, mgr_c, plain_c = api.client(), api.client(), api.client()
    try:
        sa_id = await _register(sa_c)
        mgr_id = await _register(mgr_c)
        await _register(plain_c)
        async with api.engine.begin() as conn:
            await conn.execute(SuperAdmin.__table__.insert().values(user_id=sa_id))
        # Super admin routes need a fresh TOTP check.
        r = await sa_c.get("/api/v1/superadmin/orgs")
        assert r.status_code == 403
        assert r.json()["code"] == "mfa_required"
        # A normal user cannot enrol; admins can, once.
        assert (await plain_c.post("/api/v1/admin/mfa/enroll", headers=csrf(plain_c))
                ).status_code == 403  # fmt: skip
        r = await sa_c.post("/api/v1/admin/mfa/enroll", headers=csrf(sa_c))
        secret = r.json()["secret"]
        assert r.json()["otpauth_uri"].startswith("otpauth://totp/")
        r = await sa_c.post("/api/v1/admin/mfa/verify", json={"code": "000000"}, headers=csrf(sa_c))
        if totp.totp(secret) != "000000":
            assert r.status_code == 401
        code = totp.totp(secret)
        r = await sa_c.post("/api/v1/admin/mfa/verify", json={"code": code}, headers=csrf(sa_c))
        assert r.status_code == 200
        r = await sa_c.post("/api/v1/admin/mfa/verify", json={"code": code}, headers=csrf(sa_c))
        assert r.status_code == 401  # a used time step is never accepted twice
        assert (await sa_c.post("/api/v1/admin/mfa/enroll", headers=csrf(sa_c))).status_code == 409
        r = await sa_c.post(
            "/api/v1/superadmin/orgs",
            json={"name": "Synthetic MFA Org", "manager_user_id": str(mgr_id)},
            headers=csrf(sa_c),
        )
        assert r.status_code == 201, r.text
        org = r.json()["id"]
        # The manager has the role but no MFA yet: every org route refuses.
        for path in ("inbox", "members", "audit", "referrals"):
            r = await mgr_c.get(f"/api/v1/admin/orgs/{org}/{path}")
            assert r.status_code == 403, path
            assert r.json()["code"] == "mfa_required"
        await _mfa(mgr_c)
        assert (await mgr_c.get(f"/api/v1/admin/orgs/{org}/inbox")).status_code == 200
        # Expired verification (older than ADMIN_MFA_MAX_AGE_S) is refused again.
        async with api.engine.begin() as conn:
            await conn.execute(text(
                "UPDATE sessions SET mfa_verified_at = now() - interval '2 days' "
                "WHERE user_id = :u"), {"u": mgr_id})  # fmt: skip
        assert (await mgr_c.get(f"/api/v1/admin/orgs/{org}/inbox")).status_code == 403
        # Super admin can reset someone's MFA; the reset is audited.
        r = await sa_c.delete(f"/api/v1/superadmin/mfa/{mgr_id}", headers=csrf(sa_c))
        assert r.status_code == 204
        async with api.engine.connect() as conn:
            n = (await conn.execute(select(func.count()).select_from(AuditLog).where(
                AuditLog.action == "superadmin.mfa.reset"))).scalar_one()  # fmt: skip
        assert n == 1
    finally:
        await _close(sa_c, mgr_c, plain_c)


# ---------------------------------------------------------------- subscriptions and AI gate


async def test_ai_gate_and_subscription_lifecycle(api: AdvApi) -> None:
    w = await _world(api)
    her = await _her(api, n_items=1)
    adv, org, sa = w.adv_a.client, w.org_a, w.sa.client
    base = f"/api/v1/admin/orgs/{org}"
    try:
        shared = await _share(her, org)
        body = _ai_body(shared.id, shared.item_ids, "synthetic text")

        async def ai_status(path: str = "triage") -> tuple[int, str]:
            r = await adv.post(f"{base}/ai/{path}", json=body, headers=csrf(adv))
            return r.status_code, r.json().get("code", "")

        # Free plan (default): 402 on every AI route; basic case handling still works.
        for path in ("triage", "summarize", "actions", "draft-report"):
            assert await ai_status(path) == (402, "subscription_required")
        r = await adv.post(f"{base}/ai/translate", headers=csrf(adv), json={
            "case_id": str(shared.id), "text": "x", "target_lang": "en"})  # fmt: skip
        assert r.status_code == 402
        assert (await adv.get(f"{base}/cases/{shared.id}")).status_code == 200
        # Non-member: 403 before any subscription check.
        r = await w.mgr_b.client.post(f"{base}/ai/triage", json=body, headers=csrf(w.mgr_b.client))
        assert r.status_code == 403
        assert r.json()["code"] == "org_forbidden"

        async def sub(action: str, **payload: Any) -> dict[str, Any]:
            r = await sa.post(f"/api/v1/superadmin/orgs/{org}/subscription/{action}",
                              json=payload or None, headers=csrf(sa))  # fmt: skip
            assert r.status_code == 200, r.text
            return dict(r.json())

        assert (await sub("activate", plan="insights", months=1))["features"] == [
            "case_handling", "insights"]  # fmt: skip
        assert await ai_status() == (403, "plan_feature_unavailable")
        s = await sub("activate", plan="pro", months=1)
        assert s["active"] is True
        assert (await ai_status())[0] == 200
        await sub("suspend")
        assert await ai_status() == (402, "subscription_required")
        s = await sub("extend", months=2)
        assert s["status"] == "active"
        assert (await ai_status())[0] == 200
        async with api.engine.begin() as conn:  # an expired period no longer grants AI
            await conn.execute(update(Subscription).where(Subscription.org_id == org).values(
                period_end=datetime.now(UTC) - timedelta(days=1)))  # fmt: skip
        assert await ai_status() == (402, "subscription_required")
        r = await adv.get(f"{base}/subscription")
        assert r.json()["active"] is False

        # LLM down -> triage falls back to the deterministic suggestion, labelled.
        await sub("activate", plan="enterprise", months=12)
        api.llm._handler = None
        api.llm._responses.extend([LLMTimeoutError("synthetic")])
        r = await adv.post(f"{base}/ai/triage", json=body, headers=csrf(adv))
        assert r.status_code == 200, r.text
        assert r.json()["degraded"] is True
        assert r.json()["severity"] == "high"
        assert "not available" in r.json()["label"]
        api.llm._responses.extend([LLMTimeoutError("synthetic")])
        r = await adv.post(f"{base}/ai/summarize", json=body, headers=csrf(adv))
        assert r.status_code == 503

        plans = (await her.client.get("/api/v1/plans")).json()
        assert [p["id"] for p in plans] == ["free", "pro", "insights", "enterprise"]
        actions = [
            r["action"] for r in (await w.mgr_a.client.get(f"{base}/audit?limit=500")).json()
        ]
        for a in ("superadmin.subscription.suspended", "superadmin.subscription.extended"):
            assert a in actions
    finally:
        await _close(*w.clients, her.client)


# ---------------------------------------------------------------- identified, referral, members


async def test_identified_share_referral_and_member_scope(api: AdvApi) -> None:
    w = await _world(api)
    her = await _her(api, n_items=1)
    adv, org = w.adv_a.client, w.org_a
    base = f"/api/v1/admin/orgs/{org}"
    try:
        # Identity items need identified mode.
        r = await her.client.get("/api/v1/share/preview",
                                 params={"org_id": str(org), "mode": "anonymous"})  # fmt: skip
        recips = r.json()["recipients"]
        bad = {
            "org_id": str(org), "case_id": str(her.case_id), "mode": "anonymous", "consent": True,
            "thread_public_key": b64u(generate_x25519_keypair()[0]),
            "thread_key_wrapped": b64u(b"x" * 80),
            "items": [{"ref": 0, "kind": "identity", "size_bytes": 10, "mime": "text/plain",
                       "wrapped_keys": {x["member_id"]: b64u(b"k" * 80) for x in recips}}],
        }  # fmt: skip
        r = await her.client.post("/api/v1/share", json=bad, headers=csrf(her.client))
        assert r.status_code == 422
        assert r.json()["code"] == "identity_requires_identified"
        # Consent must be explicit.
        r = await her.client.post("/api/v1/share", json={**bad, "consent": False},
                                  headers=csrf(her.client))  # fmt: skip
        assert r.status_code == 422
        # Wrapped keys must match the current recipients exactly.
        bad["items"][0]["kind"] = "evidence"
        bad["items"][0]["wrapped_keys"] = {recips[0]["member_id"]: b64u(b"k" * 80)}
        r = await her.client.post("/api/v1/share", json=bad, headers=csrf(her.client))
        assert r.status_code == 409
        assert r.json()["code"] == "recipients_changed"
        # Someone else's case cannot be shared.
        other = await _her(api, n_items=1)
        bad["case_id"] = str(other.case_id)
        bad["items"][0]["wrapped_keys"] = {x["member_id"]: b64u(b"k" * 80) for x in recips}
        r = await her.client.post("/api/v1/share", json=bad, headers=csrf(her.client))
        assert r.status_code == 404
        await other.client.aclose()

        shared = await _share(her, org, mode="identified", allow_referral=True)
        r = await her.client.post("/api/v1/share", json={**bad, "case_id": str(her.case_id)},
                                  headers=csrf(her.client))  # fmt: skip
        assert r.status_code == 409
        assert r.json()["code"] == "already_shared"

        refs = (await adv.get(f"{base}/referrals")).json()
        assert {x["id"] for x in refs} == {"gbv-helpline-7711", "police-991", "ewla"}
        assert all(x["verified"] is False and x["note"] for x in refs)
        r = await adv.post(f"{base}/cases/{shared.id}/refer", json={"referral_id": "nope"},
                           headers=csrf(adv))  # fmt: skip
        assert r.status_code == 404
        r = await adv.post(f"{base}/cases/{shared.id}/refer", json={"referral_id": "ewla"},
                           headers=csrf(adv))  # fmt: skip
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "referred"
        mine = (await her.client.get(f"/api/v1/share/{shared.id}")).json()
        assert [x["referral_id"] for x in mine["referrals"]] == ["ewla"]  # FR-SUB-6
        assert mine["referrals"][0]["name"].startswith("EWLA")

        # Identified + AI: names stay (her choice); contact details are still masked.
        await w.sa.client.post(
            f"/api/v1/superadmin/orgs/{org}/subscription/activate",
            json={"plan": "pro", "months": 1},
            headers=csrf(w.sa.client),
        )
        api.llm.recorded_calls.clear()
        r = await adv.post(
            f"{base}/ai/summarize",
            json={**_ai_body(shared.id, shared.item_ids, f"{SECRET_NAME} +251911223344"),
                  "lang": "en"},
            headers=csrf(adv),
        )  # fmt: skip
        assert r.status_code == 200, r.text
        assert r.json()["redacted"] is False
        sent = api.llm.recorded_calls[-1].user
        assert SECRET_NAME in sent
        assert "+251911223344" not in sent
        # Unknown item refs are refused (texts must belong to this case).
        r = await adv.post(
            f"{base}/ai/summarize", json=_ai_body(shared.id, [uuid.uuid4()], "x"), headers=csrf(adv)
        )
        assert r.status_code == 422

        # A member added later has no wrapped key: cannot read the old case's items.
        late = api.client()
        w.clients.append(late)
        late_admin = Admin(late, await _register(late))
        r = await w.mgr_a.client.post(f"{base}/members", json={"user_id": str(late_admin.user_id)},
                                      headers=csrf(w.mgr_a.client))  # fmt: skip
        assert r.status_code == 201
        await _mfa(late)
        await _key(late_admin, org)
        case = (await late.get(f"{base}/cases/{shared.id}")).json()
        assert all(i["wrapped_key"] is None for i in case["items"])
        r = await late.get(f"{base}/cases/{shared.id}/items/{shared.item_ids[0]}/blob")
        assert r.status_code == 404
        # Advocates cannot manage members; removing a member drops their wrapped keys.
        r = await adv.post(f"{base}/members", json={"user_id": str(uuid.uuid4())},
                           headers=csrf(adv))  # fmt: skip
        assert r.status_code == 403
        r = await w.mgr_a.client.delete(f"{base}/members/{w.adv_a.member_id}",
                                        headers=csrf(w.mgr_a.client))  # fmt: skip
        assert r.status_code == 204
        async with api.engine.connect() as conn:
            left = (await conn.execute(select(func.count()).select_from(SharedPayload).where(
                SharedPayload.member_id == w.adv_a.member_id))).scalar_one()  # fmt: skip
            gone = await conn.scalar(select(OrgMember.id).where(OrgMember.id == w.adv_a.member_id))
        assert left == 0
        assert gone is None
        assert (await adv.get(f"{base}/inbox")).status_code == 403
        # Suspending the org removes all admin access.
        r = await w.sa.client.patch(f"/api/v1/superadmin/orgs/{org}", json={"status": "suspended"},
                                    headers=csrf(w.sa.client))  # fmt: skip
        assert r.status_code == 200
        assert (await w.mgr_a.client.get(f"{base}/inbox")).status_code == 403
    finally:
        await _close(*w.clients, her.client)

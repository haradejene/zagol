"""Run the SRS section 12 fictional demo against the configured service stack.

Run `make up && make migrate && make seed && python scripts/demo_e2e.py` from Backend/.
The app is exercised through an HTTP client; PostgreSQL, Redis, and MinIO come from the stack.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import secrets
import sys
import uuid
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI
from nacl import pwhash, secret
from nacl.encoding import RawEncoder
from nacl.public import PrivateKey
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncEngine

from app.auth import totp
from app.auth.sessions import CSRF_COOKIE, CSRF_HEADER
from app.core.settings import Settings, get_settings
from app.db.models import EvidenceItem, Session, User
from app.db.session import create_engine, make_sessionmaker
from app.vault.crypto import (
    aead_decrypt,
    aead_encrypt,
    generate_x25519_keypair,
    seal_to_public_key,
    unseal_with_keypair,
)
from scripts.seed import (
    ACCOUNT_CODE,
    ACCOUNT_SECRET,
    ADVOCATE_ACCOUNT_CODE,
    DECOY_PIN,
    DEMO_ORG_ID,
    MANAGER_ACCOUNT_CODE,
    PIN,
    SAMPLE_CASE_ID,
    SURVIVOR_ID,
    hash_secret_value,
    prepare_assets,
    seed,
)
from tests.helpers.telegram_bot import FakeTelegramSession, fake_bot, tg_update
from tests.helpers.vault_client import VaultClient, b64u, b64u_dec

WEBHOOK_SECRET = secrets.token_urlsafe(32)
SYNTHETIC_TEXT = "Synthetic demo: a fictional threat to publish private photos."
HIDDEN_NAME = "Abebech Synthetic"
SHARE_AAD = b"zagol-share-aad-v1:"
THREAD_AAD = b"thread"
BENCHMARK_PATH = Path(__file__).resolve().parents[1] / "data" / "benchmark" / "demo-synthetic.jsonl"


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def _csrf(client: httpx.AsyncClient) -> dict[str, str]:
    return {CSRF_HEADER: client.cookies.get(CSRF_COOKIE, "") or ""}


def _expect(response: httpx.Response, status: int, step: str) -> dict[str, Any]:
    if response.status_code != status:
        raise AssertionError(
            f"{step}: expected HTTP {status}, received {response.status_code}: {response.text}"
        )
    if not response.content:
        return {}
    value = response.json()
    if not isinstance(value, dict):
        raise AssertionError(f"{step}: expected a JSON object")
    return value


def _expect_status(response: httpx.Response, status: int, step: str) -> None:
    if response.status_code != status:
        raise AssertionError(
            f"{step}: expected HTTP {status}, received {response.status_code}: {response.text}"
        )


def _account_secret(label: str) -> str:
    value = hash_secret_value(label)
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


async def _login(
    client: httpx.AsyncClient, account_code: str, secret: str, description: str
) -> dict[str, Any]:
    response = await client.post(
        "/api/v1/auth/code/login",
        json={"account_code": account_code, "secret": secret},
    )
    return _expect(response, 200, f"{description} login")


async def _enable_mfa(client: httpx.AsyncClient) -> None:
    enrolled = _expect(
        await client.post("/api/v1/admin/mfa/enroll", headers=_csrf(client)),
        200,
        "MFA enrollment",
    )
    verified = await client.post(
        "/api/v1/admin/mfa/verify",
        json={"code": totp.totp(enrolled["secret"])},
        headers=_csrf(client),
    )
    _expect(verified, 200, "MFA verification")


async def _record_telegram_update(
    client: httpx.AsyncClient, update: dict[str, Any], step: str
) -> None:
    response = await client.post(
        f"/api/v1/telegram/webhook/{WEBHOOK_SECRET}",
        json=update,
        headers={"X-Telegram-Bot-Api-Secret-Token": WEBHOOK_SECRET},
    )
    _expect(response, 200, step)


async def _tamper_check(engine: AsyncEngine, client: httpx.AsyncClient, case_id: uuid.UUID) -> None:
    async with make_sessionmaker(engine)() as session:
        item = await session.scalar(
            select(EvidenceItem)
            .where(EvidenceItem.case_id == case_id)
            .order_by(EvidenceItem.seq)
            .limit(1)
        )
        if item is None:
            raise AssertionError("tamper check needs a synthetic evidence item")
        item_id, previous_hash = item.id, item.item_hash
        item.item_hash = "f" * 64
        await session.commit()
    try:
        response = await client.get(f"/api/v1/cases/{case_id}/chain")
        chain = _expect(response, 200, "tamper verification")
        _require(chain["chain_valid"] is False, "a modified item hash must break the chain")
    finally:
        async with make_sessionmaker(engine)() as session:
            await session.execute(
                update(EvidenceItem)
                .where(EvidenceItem.id == item_id)
                .values(item_hash=previous_hash)
            )
            await session.commit()


async def _share_anonymously(
    survivor: httpx.AsyncClient, vc: VaultClient, org_id: uuid.UUID, case_id: uuid.UUID
) -> tuple[dict[str, Any], bytes, bytes]:
    preview = _expect(
        await survivor.get(
            "/api/v1/share/preview",
            params={"org_id": str(org_id), "mode": "anonymous", "items": 1},
        ),
        200,
        "anonymous share preview",
    )
    recipients = preview["recipients"]
    _require(len(recipients) >= 2, "demo organization must have manager and advocate recipients")

    item_key = b"SYNTHETIC-DEMO-ITEM-KEY-00000000"[:32]
    thread_public_key, thread_private_key = generate_x25519_keypair()
    plaintext = SYNTHETIC_TEXT.encode("utf-8")
    expected_ciphertext_size = len(plaintext) + 40
    draft = {
        "org_id": str(org_id),
        "case_id": str(case_id),
        "mode": "anonymous",
        "allow_referral": True,
        "consent": True,
        "thread_public_key": b64u(thread_public_key),
        "thread_key_wrapped": b64u(seal_to_public_key(thread_private_key, vc.public_key)),
        "items": [
            {
                "ref": 0,
                "size_bytes": expected_ciphertext_size,
                "mime": "text/plain",
                "category": "threat",
                "severity": "high",
                "reason_codes": ["PAYMENT_DEMAND"],
                "item_hash": hashlib.sha256(plaintext).hexdigest(),
                "wrapped_keys": {
                    recipient["member_id"]: b64u(
                        seal_to_public_key(item_key, b64u_dec(recipient["public_key"]))
                    )
                    for recipient in recipients
                },
            }
        ],
    }
    created = _expect(
        await survivor.post("/api/v1/share", json=draft, headers=_csrf(survivor)),
        201,
        "anonymous share creation",
    )
    uploaded_item = created["items"][0]
    item_id = uuid.UUID(uploaded_item["id"])
    ciphertext = aead_encrypt(
        plaintext,
        aad=SHARE_AAD + item_id.bytes,
        key=item_key,
    )
    _require(
        len(ciphertext) == expected_ciphertext_size,
        "ciphertext size is consistent",
    )
    upload = await survivor.put(
        uploaded_item["upload_path"],
        content=ciphertext,
        headers={**_csrf(survivor), "content-type": "application/octet-stream"},
    )
    _expect(upload, 204, "anonymous share item upload")
    submitted = _expect(
        await survivor.post(
            f"/api/v1/share/{created['id']}/submit",
            headers=_csrf(survivor),
        ),
        200,
        "anonymous share submission",
    )
    _require(submitted["status"] == "received", "shared case reaches the org inbox")
    return submitted, thread_public_key, thread_private_key


async def _post_thread_message(
    client: httpx.AsyncClient,
    path: str,
    recipients: list[dict[str, Any]],
    survivor_public_key: bytes,
    body: bytes,
) -> None:
    message_key = b"SYNTHETIC-DEMO-THREAD-KEY-000000"[:32]
    wrapped = {
        recipient["member_id"]: b64u(
            seal_to_public_key(message_key, b64u_dec(recipient["public_key"]))
        )
        for recipient in recipients
    }
    wrapped["survivor"] = b64u(seal_to_public_key(message_key, survivor_public_key))
    response = await client.post(
        path,
        json={
            "body_ct": b64u(aead_encrypt(body, aad=THREAD_AAD, key=message_key)),
            "wrapped_keys": wrapped,
        },
        headers=_csrf(client),
    )
    _expect(response, 201, "encrypted thread message")


async def _triage_and_analytics(
    manager: httpx.AsyncClient,
    advocate: httpx.AsyncClient,
    org_id: uuid.UUID,
    shared_id: uuid.UUID,
) -> None:
    admin_case_path = f"/api/v1/admin/orgs/{org_id}/cases/{shared_id}"
    case = _expect(await advocate.get(admin_case_path), 200, "admin case access")
    _require(case["mode"] == "anonymous", "advocate response preserves anonymous mode")
    triage = await advocate.put(
        f"{admin_case_path}/triage",
        json={"severity": "high", "risk_band": "high", "action_ids": ["safety_check_in"]},
        headers=_csrf(advocate),
    )
    _require(_expect(triage, 200, "manual admin triage")["severity"] == "high", "triage saved")

    referred = await advocate.post(
        f"{admin_case_path}/refer",
        json={"referral_id": "ewla"},
        headers=_csrf(advocate),
    )
    _expect(referred, 200, "referral")
    resolved = await manager.patch(
        admin_case_path + "/status",
        json={"status": "resolved"},
        headers=_csrf(manager),
    )
    _require(_expect(resolved, 200, "case resolution")["status"] == "resolved", "status updated")

    prefix = f"/api/v1/insights/orgs/{org_id}"
    overview = _expect(await manager.get(prefix + "/overview"), 200, "Impunity Map overview")
    trends = _expect(await manager.get(prefix + "/trends"), 200, "Impunity Map trends")
    funnel = _expect(await manager.get(prefix + "/funnel"), 200, "reported-to-resolved funnel")
    _require(overview["synthetic_data_included"] is True, "overview labels its seed data synthetic")
    _require(trends["synthetic_data_included"] is True, "trends label their seed data synthetic")
    for cell in overview["dimensions"] + trends["dimensions"]:
        _require(cell["count"] >= overview["k_anon_min"], "released cells meet k-anonymity")
    _require(funnel["k_anon_min"] >= 2, "funnel reports the configured anonymity threshold")


async def run_demo(
    app: FastAPI,
    settings: Settings,
    engine: AsyncEngine,
    telegram: FakeTelegramSession,
    *,
    emit: Callable[[str], None] = print,
) -> None:
    """Run all 13 SRS demo checkpoints; raise immediately when one does not pass."""
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    clients: list[httpx.AsyncClient] = []

    def client() -> httpx.AsyncClient:
        value = httpx.AsyncClient(transport=transport, base_url="http://demo")
        clients.append(value)
        return value

    def passed(number: int, label: str) -> None:
        emit(f"\033[32m\u2713\033[0m [synthetic] {number:02d}/13 {label}")

    survivor = client()
    manager = client()
    advocate = client()
    try:
        await _login(survivor, ACCOUNT_CODE, ACCOUNT_SECRET, "synthetic survivor")
        _require(
            uuid.UUID((await survivor.get("/api/v1/me")).json()["id"]) == SURVIVOR_ID,
            "the survivor account is the seeded synthetic persona",
        )
        keybag = _expect(await survivor.get("/api/v1/me/keybag"), 200, "read synthetic keybag")
        vc = VaultClient.unlock_from_keybag(SURVIVOR_ID, keybag, PIN)
        case_id = SAMPLE_CASE_ID

        # 1. Anonymous Stage-1 behavior matches the local detector.
        offline_text = "Synthetic demo: pay or the private photos will be posted."
        local = app.state.detector.get().detect(offline_text)
        local_severity = local.severity.label
        detected = _expect(
            await survivor.post("/api/v1/detect", json={"text": offline_text}),
            200,
            "offline detection parity",
        )
        _require(detected["severity"] == local_severity, "API and local severity match")
        _require(detected["categories"] == local.categories, "API and local categories match")
        passed(1, "offline detection parity")

        # 2. Consent-gated deep detection receives only redacted material.
        _expect(
            await survivor.post(
                "/api/v1/me/consents",
                json={"purpose": "deep_check", "granted": True},
                headers=_csrf(survivor),
            ),
            200,
            "deep-detection consent",
        )
        deep = _expect(
            await survivor.post(
                "/api/v1/detect/deep",
                json={
                    "text": f"{HIDDEN_NAME} received a synthetic threat to publish private photos.",
                    "names_to_hide": [HIDDEN_NAME],
                    "consent": True,
                    "lang": "am",
                },
            ),
            200,
            "deep detection",
        )
        _require(
            HIDDEN_NAME not in json.dumps(deep),
            "deep response omits the hidden synthetic name",
        )
        _require(deep["redaction_counts"] is not None, "deep response reports redaction")
        passed(2, "deep detection with redaction")

        # 3. Share-in seals text to the seeded synthetic case.
        ingested = _expect(
            await survivor.post(
                "/api/v1/ingest",
                json={"text": SYNTHETIC_TEXT, "case_id": str(case_id)},
                headers=_csrf(survivor),
            ),
            200,
            "share-in ingestion",
        )
        _require(uuid.UUID(ingested["case_id"]) == case_id, "share-in uses the seeded case")
        passed(3, "share-in ingestion")

        # 4. A recorded Telegram link and forward use the bot's fake API session.
        link_code = _expect(
            await survivor.post("/api/v1/telegram/link-code", headers=_csrf(survivor)),
            200,
            "Telegram link code",
        )["code"]
        await _record_telegram_update(
            survivor,
            tg_update(901, user_id=71_001, text=f"/start {link_code}"),
            "recorded Telegram link update",
        )
        _require(
            _expect(await survivor.get("/api/v1/telegram/status"), 200, "Telegram status")[
                "linked"
            ],
            "recorded update links the synthetic account",
        )
        before_messages = len(telegram.sent_messages)
        await _record_telegram_update(
            survivor,
            tg_update(902, user_id=71_001, text=SYNTHETIC_TEXT),
            "recorded Telegram forward",
        )
        _require(len(telegram.sent_messages) > before_messages, "fake Telegram bot replied")
        passed(4, "recorded Telegram link and forward")

        # 5. Modifying an evidence hash invalidates the signed hash chain.
        await _tamper_check(engine, survivor, case_id)
        passed(5, "evidence-chain tamper detection")

        # 6. Issue a pack manifest, verify it publicly, and render the PDF.
        issued = _expect(
            await survivor.post(f"/api/v1/cases/{case_id}/manifest", headers=_csrf(survivor)),
            201,
            "evidence pack manifest",
        )
        public = client()
        verified = _expect(
            await public.get(f"/api/v1/verify/{issued['code']}"),
            200,
            "public pack verification",
        )
        _require(verified["valid"] and verified["found"], "the pack signature verifies")
        items = issued["manifest"].get("items", [])
        if items:
            rendered = await survivor.post(
                "/api/v1/packs/render",
                json={
                    "code": issued["code"],
                    "manifest": issued["manifest"],
                    "items": [
                        {"seq": int(item["seq"]), "text": "Synthetic demo evidence"}
                        for item in items
                    ],
                },
                headers=_csrf(survivor),
            )
            _expect_status(rendered, 200, "PDF pack rendering")
            _require(
                rendered.headers.get("content-type") == "application/pdf",
                "pack render returns a PDF",
            )
        passed(6, "evidence pack and verification code")

        # 7. Code Red returns locally authored Amharic safety steps.
        code_red = _expect(
            await survivor.get("/api/v1/codered/steps", params={"lang": "am"}),
            200,
            "Code Red guidance",
        )
        _require(code_red["language"] == "am" and code_red["steps"], "Amharic Code Red steps exist")
        passed(7, "Code Red safety guidance")

        # 8. Registering and checking a near-duplicate perceptual hash uses no image bytes.
        base_hash = "0f1e2d3c4b5a6978"
        registered = _expect(
            await survivor.post(
                "/api/v1/photo/hashes",
                json={"algo": "dhash", "hash_hex": base_hash},
                headers=_csrf(survivor),
            ),
            201,
            "photo hash registration",
        )
        near_hash = f"{int(base_hash, 16) ^ 0b111:016x}"
        match = _expect(
            await survivor.post(
                "/api/v1/photo/check",
                json={"algo": "dhash", "hash_hex": near_hash, "threshold": 8},
                headers=_csrf(survivor),
            ),
            200,
            "near-duplicate photo check",
        )
        _require(match["matched"] is True and match["min_distance"] == 3, "near duplicate is found")
        _expect_status(
            await survivor.delete(
                f"/api/v1/photo/hashes/{registered['id']}",
                headers=_csrf(survivor),
            ),
            204,
            "photo hash removal",
        )
        passed(8, "photo hash near-duplicate check")

        # 9. A trusted synthetic contact accepts a Circle invite through a recorded bot update.
        invite = _expect(
            await survivor.post(
                "/api/v1/circle/contacts",
                json={"channel": "telegram", "alias": "Synthetic trusted contact"},
                headers=_csrf(survivor),
            ),
            201,
            "Circle invitation",
        )
        await _record_telegram_update(
            survivor,
            tg_update(
                903,
                user_id=72_001,
                text=f"/start {invite['telegram_start_param']}",
            ),
            "recorded Circle acceptance",
        )
        alert = _expect(
            await survivor.post("/api/v1/circle/alert", json={}, headers=_csrf(survivor)),
            202,
            "synthetic Circle alert",
        )
        _require(alert["recipients"] == 1, "only the accepted synthetic contact is alerted")
        passed(9, "Circle alert")

        # 10. Submit an anonymous, encrypted case share to the seeded advocate organization.
        await _login(
            manager,
            MANAGER_ACCOUNT_CODE,
            _account_secret("manager"),
            "synthetic manager",
        )
        await _login(
            advocate,
            ADVOCATE_ACCOUNT_CODE,
            _account_secret("advocate"),
            "synthetic advocate",
        )
        await _enable_mfa(manager)
        await _enable_mfa(advocate)
        shared, thread_public_key, thread_private_key = await _share_anonymously(
            survivor, vc, DEMO_ORG_ID, case_id
        )
        _require(shared["mode"] == "anonymous", "the shared case is anonymous")
        passed(10, "anonymous advocate share")

        # 11. Both parties can post to the encrypted thread using per-recipient wrapped keys.
        admin_case = _expect(
            await advocate.get(f"/api/v1/admin/orgs/{DEMO_ORG_ID}/cases/{shared['id']}"),
            200,
            "advocate shared-case view",
        )
        await _post_thread_message(
            advocate,
            f"/api/v1/admin/orgs/{DEMO_ORG_ID}/cases/{shared['id']}/thread",
            admin_case["recipients"],
            b64u_dec(admin_case["thread_public_key"]),
            b"Synthetic advocate reply",
        )
        thread = _expect(
            await survivor.get(f"/api/v1/share/{shared['id']}/thread"),
            200,
            "survivor thread view",
        )
        first = thread["messages"][0]
        message_key = unseal_with_keypair(
            b64u_dec(first["wrapped_key"]),
            public_key=thread_public_key,
            private_key=thread_private_key,
        )
        _require(
            aead_decrypt(b64u_dec(first["body_ct"]), aad=THREAD_AAD, key=message_key)
            == b"Synthetic advocate reply",
            "survivor decrypts the advocate's ciphertext",
        )
        await _post_thread_message(
            survivor,
            f"/api/v1/share/{shared['id']}/thread",
            thread["recipients"],
            thread_public_key,
            b"Synthetic survivor reply",
        )
        passed(11, "encrypted anonymous case thread")

        # 12. Admin triage, scoped analytics, Amharic USSD, and synthetic benchmark summary.
        await _triage_and_analytics(manager, advocate, DEMO_ORG_ID, uuid.UUID(shared["id"]))
        simulator = _expect(
            await survivor.post(
                "/api/v1/channels/ussd/simulator",
                json={"language": "am", "text": ""},
            ),
            200,
            "Amharic USSD simulator",
        )
        _require(
            simulator["synthetic"] is True and simulator["needs_native_review"] is True,
            "USSD demo is labelled synthetic and native-review pending",
        )
        _require(
            any("\u1200" <= char <= "\u137f" for char in simulator["response"]),
            "USSD contains Amharic text",
        )
        benchmark_rows = [
            json.loads(line)
            for line in BENCHMARK_PATH.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        _require(
            bool(benchmark_rows)
            and all(row.get("source") == "synthetic" for row in benchmark_rows),
            "the demo benchmark subset is explicitly synthetic",
        )
        breakdown = Counter((row["language"], row["script"]) for row in benchmark_rows)
        emit(
            "  synthetic benchmark: "
            + ", ".join(
                f"{language}/{script}={count}"
                for (language, script), count in sorted(breakdown.items())
            )
        )
        passed(12, "admin triage, Impunity Map, Amharic USSD, benchmark table")

        # 13. The alternate keybag slot opens a distinct decoy vault; panic revokes the session.
        alternate = keybag["alternate"]
        kdf = alternate["kdf_params"]
        decoy_kek = pwhash.argon2id.kdf(
            secret.SecretBox.KEY_SIZE,
            DECOY_PIN.encode("utf-8"),
            b64u_dec(kdf["salt"]),
            opslimit=kdf["opslimit"],
            memlimit=kdf["memlimit"],
            encoder=RawEncoder,
        )
        decoy_private = bytes(
            secret.SecretBox(decoy_kek).decrypt(b64u_dec(alternate["wrapped_private_key"]))
        )
        _require(
            bytes(PrivateKey(decoy_private).public_key) == b64u_dec(alternate["public_key"]),
            "the synthetic duress PIN unlocks its alternate key",
        )
        _require(
            alternate["public_key"] != keybag["primary"]["public_key"],
            "primary and duress vaults use distinct keys",
        )
        _expect(
            await survivor.post("/api/v1/auth/panic", headers=_csrf(survivor)),
            204,
            "panic wipe",
        )
        _require(
            (await survivor.get("/api/v1/me")).status_code == 401,
            "panic revokes the session immediately",
        )
        cleanup = client()
        await _login(cleanup, ACCOUNT_CODE, ACCOUNT_SECRET, "synthetic account cleanup")
        _expect(
            await cleanup.request(
                "DELETE",
                "/api/v1/me",
                json={"confirm": True},
                headers=_csrf(cleanup),
            ),
            204,
            "synthetic account cleanup",
        )
        async with make_sessionmaker(engine)() as session:
            user = await session.get(User, SURVIVOR_ID)
            active_sessions = await session.scalar(
                select(func.count()).select_from(Session).where(Session.user_id == SURVIVOR_ID)
            )
        _require(
            user is None and active_sessions == 0,
            "panic cleanup removes account and sessions",
        )
        passed(13, "duress keybag and panic/account/session cleanup")
    finally:
        for value in clients:
            await value.aclose()


async def _run_local() -> int:
    settings = get_settings()
    if settings.app_env == "prod":
        print("demo_e2e: refusing to run against prod", file=sys.stderr)
        return 1

    engine = create_engine(settings.database_url, role=None)
    try:
        async with make_sessionmaker(engine)() as session:
            await seed(session, settings)
            await session.commit()
        await prepare_assets(settings)

        from pydantic import SecretStr

        from app.ai.llm import FakeClient, LLMGateway
        from app.core.logging import configure_logging
        from app.main import create_app

        config = settings.model_copy(
            update={
                "telegram_webhook_secret": SecretStr(WEBHOOK_SECRET),
                "telegram_bot_username": "zagol_synthetic_bot",
            }
        )
        app = create_app(config)
        telegram = FakeTelegramSession()
        async with app.router.lifespan_context(app):
            old_bot = app.state.telegram_bot
            if old_bot is not None:
                await old_bot.session.close()
            app.state.telegram_bot = fake_bot(telegram)
            app.state.llm = LLMGateway(FakeClient(), enabled=False)
            configure_logging(config.log_level)
            await run_demo(app, config, engine, telegram)
    finally:
        await engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_run_local()))

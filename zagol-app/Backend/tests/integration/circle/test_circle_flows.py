"""S12 integration (Postgres, Redis, MinIO; fake Telegram session and fake SMS provider).

Covers invite/accept/revoke (Telegram deep link and phone link), max 5 contacts, alert delivery,
the no-content guarantee in payloads, DB, Redis and logs, duress parity, take-over scope
enforcement, and the 30-day purge with frozen time. Synthetic data only.
"""

from __future__ import annotations

import base64
import io
import json
import secrets
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from freezegun import freeze_time
from pydantic import SecretStr
from sqlalchemy import insert, select

from app.core.logging import configure_logging
from app.core.settings import Settings
from app.db.models.circle import Alert
from app.db.session import create_engine, make_sessionmaker
from app.main import create_app
from app.vault.crypto import (
    aead_decrypt,
    build_item_aad,
    generate_x25519_keypair,
    seal_to_public_key,
    unseal_with_keypair,
)
from app.workers.retention import sweep_alerts
from tests.helpers.telegram import TEST_BOT_TOKEN
from tests.helpers.telegram_bot import FakeTelegramSession, fake_bot, tg_update
from tests.helpers.vault_client import VaultClient, b64u
from tests.integration.auth.conftest import csrf
from tests.privacy.canary import Canaries, scan
from tests.privacy.erasure import dump_db_text, dump_redis

pytestmark = pytest.mark.integration
WEBHOOK = "synthetic-circle-webhook-secret-0123456789"
PIN = "246810"


@dataclass
class FakeSms:
    sent: list[tuple[str, str]] = field(default_factory=list)

    async def send(self, to_e164: str, text: str) -> None:
        self.sent.append((to_e164, text))


@dataclass
class CircleApi:
    app: FastAPI
    settings: Settings
    logs: io.StringIO
    tg: FakeTelegramSession
    sms: FakeSms

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app),
            base_url="http://test",
            headers={"user-agent": "Mozilla/5.0 (Linux; Android 14) synthetic"},
        )

    async def webhook(self, update: dict[str, Any]) -> None:
        async with self.client() as c:
            r = await c.post(
                f"/api/v1/telegram/webhook/{WEBHOOK}",
                json=update,
                headers={"X-Telegram-Bot-Api-Secret-Token": WEBHOOK},
            )
        assert r.status_code == 200, r.text


@pytest.fixture
async def api(db_url: str) -> AsyncIterator[CircleApi]:
    settings = Settings(
        app_env="test",
        database_url=db_url,
        secret_key=SecretStr(secrets.token_urlsafe(32)),
        hmac_pepper=SecretStr(secrets.token_urlsafe(32)),
        telegram_bot_token=SecretStr(TEST_BOT_TOKEN),
        telegram_webhook_secret=SecretStr(WEBHOOK),
        telegram_bot_username="zagol_synthetic_bot",
        argon2_profile="min",
    )
    app = create_app(settings)
    logs = io.StringIO()
    configure_logging("DEBUG", stream=logs)
    tg = FakeTelegramSession()
    sms = FakeSms()
    async with app.router.lifespan_context(app):
        app.state.telegram_bot = fake_bot(tg)
        app.state.sms_provider = sms
        yield CircleApi(app, settings, logs, tg, sms)


async def _register(c: httpx.AsyncClient) -> uuid.UUID:
    r = await c.post(
        "/api/v1/auth/code/register",
        json={"secret": b64u(secrets.token_bytes(32)), "language": "en"},
    )
    assert r.status_code == 201, r.text
    return uuid.UUID(r.json()["id"])


async def _invite(c: httpx.AsyncClient, **body: Any) -> httpx.Response:
    return await c.post("/api/v1/circle/contacts", json=body, headers=csrf(c))


# ---------------------------------------------------------------- invite / accept / revoke


async def test_invite_accept_revoke_and_max_five(api: CircleApi) -> None:
    async with api.client() as her:
        await _register(her)
        r = await _invite(her, channel="telegram", alias="Selam")
        assert r.status_code == 201, r.text
        tg_inv = r.json()
        assert tg_inv["telegram_start_param"].startswith("c_")
        assert tg_inv["telegram_link"].startswith("https://t.me/zagol_synthetic_bot?start=c_")
        assert "press Start" in tg_inv["instructions"]  # bots cannot message non-starters
        assert api.tg.sent_messages == []  # nobody is contacted before accepting

        # Telegram acceptance through a recorded update.
        await api.webhook(
            tg_update(1, user_id=5_001, text=f"/start {tg_inv['telegram_start_param']}")
        )
        assert api.tg.sent_messages[-1]["chat_id"] == 5_001
        assert "Selam" in api.tg.sent_messages[-1]["text"]
        # Replay of the one-time token fails.
        await api.webhook(
            tg_update(2, user_id=5_002, text=f"/start {tg_inv['telegram_start_param']}")
        )
        assert "not valid" in api.tg.sent_messages[-1]["text"]

        phones = [f"+2519{n:08d}" for n in range(10_000_001, 10_000_005)]
        phone_invites = []
        for p in phones:
            r = await _invite(her, channel="phone", phone=p)
            assert r.status_code == 201, r.text
            phone_invites.append(r.json())
        r = await _invite(her, channel="phone", phone="+251900000099")
        assert r.status_code == 409
        assert r.json()["code"] == "circle_full"

        # Phone-link acceptance (anonymous contact): one-time.
        async with api.client() as contact:
            tok = phone_invites[0]["invite_token"]
            r = await contact.post("/api/v1/circle/invitations/accept", json={"token": tok})
            assert r.status_code == 200, r.text
            assert r.json() == {"accepted": True, "linked_account": False}
            r = await contact.post("/api/v1/circle/invitations/accept", json={"token": tok})
            assert r.status_code == 404
        # A Telegram invite cannot be accepted by phone link.
        r = await _invite(her, channel="phone", phone=phones[0])
        assert r.status_code == 409  # still full, and that number is already in the circle

        contacts = (await her.get("/api/v1/circle/contacts")).json()
        states = sorted(c["state"] for c in contacts)
        assert states == ["accepted", "accepted", "invited", "invited", "invited"]

        r = await her.delete(f"/api/v1/circle/contacts/{phone_invites[1]['id']}", headers=csrf(her))
        assert r.status_code == 204
        assert len((await her.get("/api/v1/circle/contacts")).json()) == 4
        r = await _invite(her, channel="telegram")
        assert r.status_code == 201
        async with api.client() as contact:
            r = await contact.post(
                "/api/v1/circle/invitations/accept", json={"token": r.json()["invite_token"]}
            )
        assert r.status_code == 409
        assert r.json()["code"] == "use_telegram_bot"


# ---------------------------------------------------------------- alerts


async def _circle_with_two_contacts(api: CircleApi, her: httpx.AsyncClient, k: Canaries) -> None:
    await _register(her)
    r = await _invite(her, channel="telegram", alias=f"Selam {k.message}")
    await api.webhook(
        tg_update(10, user_id=6_001, text=f"/start {r.json()['telegram_start_param']}")
    )
    r = await _invite(her, channel="phone", phone=k.phone, alias=f"Selam {k.message}")
    async with api.client() as contact:
        await contact.post(
            "/api/v1/circle/invitations/accept", json={"token": r.json()["invite_token"]}
        )


async def test_alert_delivery_no_content_and_duress_parity(api: CircleApi) -> None:
    k = Canaries()
    async with api.client() as her:
        await _circle_with_two_contacts(api, her, k)
        api.tg.sent_messages.clear()

        r = await her.post("/api/v1/circle/alert", json={}, headers=csrf(her))
        assert r.status_code == 202, r.text
        normal = r.json()
        assert normal["recipients"] == 2
        # Telegram first, SMS through the provider interface.
        assert [m["chat_id"] for m in api.tg.sent_messages] == [6_001]
        assert [to for to, _ in api.sms.sent] == [k.phone]
        for text in [api.tg.sent_messages[0]["text"], api.sms.sent[0][1]]:
            assert "I need help" in text
            assert "location" not in text.lower()  # no location unless she opts in

        lat, lon = 9.0123, 38.7654
        r = await her.post(
            "/api/v1/circle/alert",
            json={"share_location": True, "location": {"lat": lat, "lon": lon}},
            headers=csrf(her),
        )
        assert r.status_code == 202
        assert "9.01230, 38.76540" in api.sms.sent[-1][1]
        r = await her.post(
            "/api/v1/circle/alert", json={"location": {"lat": lat, "lon": lon}}, headers=csrf(her)
        )
        assert r.status_code == 422  # location without opt-in is refused

        r = await her.post("/api/v1/circle/duress", json={}, headers=csrf(her))
        duress = r.json()
        assert r.status_code == 202
        assert set(duress) == set(normal)
        assert {k_: v for k_, v in duress.items() if k_ != "alert_id"} == {
            k_: v for k_, v in normal.items() if k_ != "alert_id"
        }
        assert "quietly" in api.sms.sent[-1][1]

        # Danger Protocol wiring: protocol templates; alert only on her explicit choice.
        r = await her.post(
            "/api/v1/circle/danger-protocol",
            json={"text": "I will kill you tonight, I know where you live"},
            headers=csrf(her),
        )
        body = r.json()
        assert body["level"] == "urgent"
        assert body["alert"] is None
        assert body["auto_contacted"] is False
        assert body["circle_contacts"] == 2
        assert body["suggest_circle_alert"] is True
        sent_before = len(api.sms.sent)
        r = await her.post(
            "/api/v1/circle/danger-protocol", json={"send_alert": True}, headers=csrf(her)
        )
        assert r.json()["alert"]["recipients"] == 2
        assert len(api.sms.sent) == sent_before + 1

    engine = create_engine(api.settings.database_url, role=None)
    try:
        async with make_sessionmaker(engine)() as s:
            rows = (await s.scalars(select(Alert))).all()
            assert sorted(a.kind for a in rows) == ["danger", "duress", "help", "help"]
            assert all(a.delivered == 2 and a.failed == 0 for a in rows)
        db_text = await dump_db_text(engine)
    finally:
        await engine.dispose()
    sinks = {
        "logs": api.logs.getvalue(),
        "db": db_text,
        "redis": await dump_redis(api.app.state.resources.redis),
    }
    assert scan(sinks, k) == []  # alias and phone are sealed at rest and never logged
    for sink in sinks.values():
        assert "38.765" not in sink  # location is never stored, queued or logged


async def test_failed_telegram_delivery_is_counted(api: CircleApi) -> None:
    async with api.client() as her:
        await _register(her)
        r = await _invite(her, channel="telegram")
        await api.webhook(
            tg_update(20, user_id=9_999, text=f"/start {r.json()['telegram_start_param']}")
        )
        api.tg.fail_chats.add(9_999)  # she later blocks the bot
        r = await her.post("/api/v1/circle/alert", json={}, headers=csrf(her))
        assert r.status_code == 202
    engine = create_engine(api.settings.database_url, role=None)
    try:
        async with make_sessionmaker(engine)() as s:
            alert = await s.get(Alert, uuid.UUID(r.json()["alert_id"]))
            assert alert is not None
            assert (alert.delivered, alert.failed, alert.delivered_at) == (0, 1, None)
    finally:
        await engine.dispose()
    assert "circle_alert_send_failed" in api.logs.getvalue()


# ---------------------------------------------------------------- take-over


async def test_takeover_scope_enforcement(api: CircleApi) -> None:
    contact_pk, contact_sk = generate_x25519_keypair()
    async with api.client() as her, api.client() as contact, api.client() as stranger:
        owner = await _register(her)
        _vc, bag = VaultClient.create_with_keybag(user_id=owner, pin=PIN)
        assert (await her.put("/api/v1/me/keybag", json=bag, headers=csrf(her))).status_code == 200
        vc = VaultClient.unlock_from_keybag(owner, (await her.get("/api/v1/me/keybag")).json(), PIN)
        r = await her.post(
            "/api/v1/cases", json={"title_ct": b64u(vc.encrypt_title("synthetic case"))},
            headers=csrf(her),
        )  # fmt: skip
        case_id = uuid.UUID(r.json()["id"])
        items = []
        now = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
        for i in range(3):
            up = vc.seal_item(
                case_id=case_id,
                plaintext=f"synthetic item {i}",
                captured_at=now + timedelta(seconds=i),
            )
            r = await her.post(
                f"/api/v1/cases/{case_id}/items",
                files={"file": ("x.bin", up.ciphertext, "application/octet-stream")},
                data={"metadata": up.metadata_json(expected_seq=i)},
                headers=csrf(her),
            )
            assert r.status_code == 201, r.text
            items.append(up)

        await _register(contact)
        await _register(stranger)
        r = await _invite(her, channel="phone", phone="+251911000111")
        contact_id = r.json()["id"]
        r = await contact.post(
            "/api/v1/circle/invitations/accept",
            json={"token": r.json()["invite_token"], "public_key": b64u(contact_pk)},
            headers=csrf(contact),
        )
        assert r.json()["linked_account"] is True

        def rewrap(up: Any) -> str:  # her client: unwrap with her key, wrap to the contact's
            key = unseal_with_keypair(
                up.wrapped_item_key, public_key=vc.public_key, private_key=vc.private_key
            )
            return b64u(seal_to_public_key(key, contact_pk))

        r = await her.post(
            "/api/v1/circle/takeover/grant",
            json={"contact_id": contact_id, "items": [
                {"item_id": str(u.item_id), "wrapped_item_key": rewrap(u)} for u in items[:2]
            ]},
            headers=csrf(her),
        )  # fmt: skip
        assert r.status_code == 200, r.text
        assert r.json()["items"] == 2

        listed = (await contact.get(f"/api/v1/circle/takeover/{owner}/items")).json()
        assert sorted(x["item_id"] for x in listed) == sorted(str(u.item_id) for u in items[:2])
        for x in listed:
            blob = await contact.get(f"/api/v1/circle/takeover/{owner}/items/{x['item_id']}/blob")
            assert blob.status_code == 200
            key = unseal_with_keypair(
                _b64d(x["wrapped_item_key"]), public_key=contact_pk, private_key=contact_sk
            )
            aad = build_item_aad(uuid.UUID(x["item_id"]), case_id, owner)
            envelope = json.loads(aead_decrypt(blob.content, aad=aad, key=key)[16:])  # salt(16)
            assert _b64d(envelope["content_b64"]).startswith(b"synthetic item")

        unselected = items[2].item_id
        for path in (
            f"/api/v1/circle/takeover/{owner}/items/{unselected}/blob",
            f"/api/v1/items/{unselected}/blob",
        ):
            assert (await contact.get(path)).status_code == 404
        assert (await stranger.get(f"/api/v1/circle/takeover/{owner}/items")).json() == []
        r = await stranger.get(f"/api/v1/circle/takeover/{owner}/items/{items[0].item_id}/blob")
        assert r.status_code == 404

        # A second contact cannot be granted while the first holds take-over.
        r = await _invite(her, channel="phone", phone="+251911000222")
        r = await her.post(
            "/api/v1/circle/takeover/grant",
            json={"contact_id": r.json()["id"], "items": [
                {"item_id": str(items[0].item_id), "wrapped_item_key": rewrap(items[0])}
            ]},
            headers=csrf(her),
        )  # fmt: skip
        assert r.status_code == 409

        # Revoke one item, then everything.
        r = await her.post(
            "/api/v1/circle/takeover/revoke",
            json={"contact_id": contact_id, "item_ids": [str(items[0].item_id)]},
            headers=csrf(her),
        )
        assert r.json()["items"] == 1
        r = await contact.get(f"/api/v1/circle/takeover/{owner}/items/{items[0].item_id}/blob")
        assert r.status_code == 404
        r = await her.post(
            "/api/v1/circle/takeover/revoke", json={"contact_id": contact_id}, headers=csrf(her)
        )
        assert (await contact.get(f"/api/v1/circle/takeover/{owner}/items")).json() == []


def _b64d(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


# ---------------------------------------------------------------- 30-day purge


async def test_alert_purge_with_frozen_time(api: CircleApi) -> None:
    async with api.client() as her:
        uid = await _register(her)
    engine = create_engine(api.settings.database_url, role=None)
    sm = make_sessionmaker(engine)
    t0 = datetime(2026, 11, 1, 9, 0, tzinfo=UTC)
    try:
        async with engine.begin() as conn:
            for days in (0, 29, 31, 45):
                await conn.execute(
                    insert(Alert).values(
                        id=uuid.uuid4(), user_id=uid, kind="help", sent_at=t0 - timedelta(days=days)
                    )
                )
        with freeze_time(t0):
            ctx = {"sessionmaker": sm, "settings": api.settings}
            assert await sweep_alerts(ctx) == 2
        async with sm() as s:
            mine = await s.scalars(select(Alert).where(Alert.user_id == uid))
            left = sorted((t0 - a.sent_at).days for a in mine.all())
        assert left == [0, 29]
    finally:
        await engine.dispose()

"""S10: Telegram bot (aiogram 3 webhook, linking, forward flow, group flagging, unlink, /delete_all)
and /api/v1/ingest transient-then-seal tests + privacy canary checks.
"""

from __future__ import annotations

import io
import json
import time
import uuid
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from typing import Any

import httpx
import pytest
from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.methods import SendMessage, TelegramMethod
from fastapi import FastAPI
from nacl.public import PrivateKey
from pydantic import SecretStr
from sqlalchemy.sql import Delete, Insert, Select
from sqlalchemy.sql import Update as SqlUpdate

from app.ai.llm import FakeClient, LLMGateway
from app.auth.deps import get_db, get_redis, get_resources
from app.auth.rbac import Principal, Roles, optional_principal
from app.core.logging import configure_logging
from app.core.ratelimit import Decision
from app.core.resources import Resources
from app.core.settings import Settings
from app.core.time import utcnow
from app.db.models.audit import AuditLog
from app.db.models.auth import Consent, KeyBag
from app.db.models.telegram import TelegramGroupConfig, TelegramLink
from app.db.models.users import User
from app.db.models.vault import Case, ChainReceipt, EvidenceItem
from app.main import create_app
from app.vault.crypto import aead_decrypt, build_item_aad, unseal_with_keypair
from tests.helpers.vault_fakes import InMemoryS3
from tests.privacy.canary import Canaries, scan

WEBHOOK_SECRET = "synthetic-webhook-secret-token-32chars"


class _AllowAll:
    async def hit(self, scope: str, key: str, *, limit: int, window_s: int) -> Decision:
        return Decision(True, limit, limit, 0)


class InMemoryRedis:
    def __init__(self) -> None:
        self.data: dict[str, str] = {}

    async def get(self, key: str) -> str | None:
        return self.data.get(key)

    async def set(self, key: str, value: str, *, ex: int | None = None) -> bool:
        self.data[key] = str(value)
        return True

    async def delete(self, *keys: str) -> int:
        removed = 0
        for k in keys:
            if k in self.data:
                del self.data[k]
                removed += 1
        return removed

    def dump_text(self) -> str:
        return "\n".join(f"{k}={v}" for k, v in self.data.items())


@dataclass
class _ScalarRes:
    rows: list[Any]

    def scalar_one_or_none(self) -> Any:
        return self.rows[0] if self.rows else None

    def scalar_one(self) -> Any:
        return self.rows[0] if self.rows else 0

    def all(self) -> list[Any]:
        return list(self.rows)

    def scalars(self) -> list[Any]:
        return list(self.rows)


class FakeTelegramSession(BaseSession):
    """Captures outbound Telegram Bot API calls in memory without network I/O."""

    def __init__(self) -> None:
        super().__init__()
        self.sent_messages: list[dict[str, Any]] = []

    async def make_request(
        self,
        bot: Bot,
        method: TelegramMethod[Any],
        timeout: int | None = None,  # noqa: ASYNC109
    ) -> Any:
        if isinstance(method, SendMessage):
            self.sent_messages.append({"chat_id": method.chat_id, "text": method.text})
            return {
                "message_id": len(self.sent_messages),
                "date": 1_800_000_000,
                "chat": {"id": method.chat_id, "type": "private"},
                "text": method.text,
            }
        return True

    async def stream_content(
        self,
        url: str,
        headers: dict[str, Any] | None = None,
        timeout: int = 30,  # noqa: ASYNC109
        chunk_size: int = 65536,
        raise_for_status: bool = True,
    ) -> AsyncIterator[bytes]:
        if False:
            yield b""

    async def close(self) -> None:
        return None


@dataclass
class _Store:
    users: dict[uuid.UUID, User] = field(default_factory=dict)
    keybags: dict[uuid.UUID, KeyBag] = field(default_factory=dict)
    consents: list[Consent] = field(default_factory=list)
    links: dict[uuid.UUID, TelegramLink] = field(default_factory=dict)
    groups: dict[uuid.UUID, TelegramGroupConfig] = field(default_factory=dict)
    cases: dict[uuid.UUID, Case] = field(default_factory=dict)
    items: dict[uuid.UUID, EvidenceItem] = field(default_factory=dict)
    receipts: dict[uuid.UUID, ChainReceipt] = field(default_factory=dict)
    audits: list[AuditLog] = field(default_factory=list)

    def dump_text(self) -> str:
        parts: list[str] = []
        for u in self.users.values():
            parts.append(f"user:{u.id}:{u.pseudonym}:{u.language}")
        for lk in self.links.values():
            parts.append(f"link:{lk.id}:{lk.telegram_user_id_hash.hex()}:{lk.chat_id_ct!r}")
        for c in self.cases.values():
            parts.append(f"case:{c.id}:{c.title_ct!r}:{c.next_seq}")
        for it in self.items.values():
            parts.append(
                f"item:{it.id}:{it.seq}:{it.ciphertext_ref}:{it.item_hash}:{it.chain_hash}:{it.severity}"
            )
        for a in self.audits:
            parts.append(f"audit:{a.action}:{a.meta}")
        return "\n".join(parts)


class _FakeDB:
    def __init__(self, store: _Store) -> None:
        self.store = store

    def add(self, obj: Any) -> None:
        if isinstance(obj, User):
            self.store.users[obj.id] = obj
        elif isinstance(obj, KeyBag):
            self.store.keybags[obj.user_id] = obj
        elif isinstance(obj, Consent):
            self.store.consents.append(obj)
        elif isinstance(obj, TelegramLink):
            self.store.links[obj.id] = obj
        elif isinstance(obj, TelegramGroupConfig):
            self.store.groups[obj.id] = obj
        elif isinstance(obj, Case):
            if obj.created_at is None:
                obj.created_at = utcnow()
            self.store.cases[obj.id] = obj
        elif isinstance(obj, EvidenceItem):
            self.store.items[obj.id] = obj
        elif isinstance(obj, ChainReceipt):
            self.store.receipts[obj.id] = obj
        elif isinstance(obj, AuditLog):
            self.store.audits.append(obj)

    async def flush(self) -> None:
        return None

    async def refresh(self, obj: Any) -> None:
        return None

    async def get(self, model: type[Any], pk: Any) -> Any:
        if model is EvidenceItem:
            return self.store.items.get(pk)
        if model is Case:
            return self.store.cases.get(pk)
        return None

    async def scalar(self, stmt: Any) -> Any:
        res = await self.execute(stmt)
        return res.scalar_one_or_none()

    async def execute(self, stmt: Any) -> Any:
        if isinstance(stmt, Insert) and stmt.table.name == "audit_logs":
            params = stmt.compile().params
            self.store.audits.append(
                AuditLog(
                    id=params.get("id", uuid.uuid4()),
                    actor_kind=params.get("actor_kind", "system"),
                    actor_id=params.get("actor_id"),
                    action=params.get("action", ""),
                    target_kind=params.get("target_kind"),
                    target_id=params.get("target_id"),
                    meta=params.get("meta") or {},
                )
            )
            return _ScalarRes([])

        if isinstance(stmt, Delete):
            tbl = stmt.table.name
            if tbl == "cases":
                uid = self._eq_val(stmt, "user_id")
                for cid in [k for k, v in self.store.cases.items() if v.user_id == uid]:
                    del self.store.cases[cid]
                for iid in [k for k, v in self.store.items.items() if v.user_id == uid]:
                    del self.store.items[iid]
                return _ScalarRes([])
            if tbl == "telegram_links":
                uid = self._eq_val(stmt, "user_id")
                for lid in [k for k, v in self.store.links.items() if v.user_id == uid]:
                    del self.store.links[lid]
                return _ScalarRes([])
            return _ScalarRes([])

        if isinstance(stmt, SqlUpdate):
            tbl = stmt.table.name
            if tbl == "telegram_links":
                tg_hash = self._eq_val(stmt, "telegram_user_id_hash")
                by_user = self._eq_val(stmt, "user_id")
                updated = 0
                for lk in self.store.links.values():
                    match = (
                        lk.user_id == by_user
                        if tg_hash is None
                        else lk.telegram_user_id_hash == tg_hash
                    )
                    if match and lk.unlinked_at is None:
                        lk.unlinked_at = utcnow()
                        updated += 1
                return type("R", (), {"rowcount": updated})()
            return type("R", (), {"rowcount": 0})()

        if isinstance(stmt, Select):
            cols = list(stmt.column_descriptions)
            entity = cols[0].get("entity")
            if cols[0].get("name") == "count" or "count(" in str(cols[0].get("expr", "")).lower():
                uid = self._eq_val(stmt, "user_id")
                return _ScalarRes([sum(1 for c in self.store.cases.values() if c.user_id == uid)])
            if cols[0].get("name") == "purpose":
                uid = self._eq_val(stmt, "user_id")
                return _ScalarRes(
                    [
                        c.purpose
                        for c in self.store.consents
                        if c.user_id == uid and c.state == "granted"
                    ]
                )
            if entity is KeyBag:
                uid = self._eq_val(stmt, "user_id")
                bag = self.store.keybags.get(uid)
                return _ScalarRes([bag] if bag else [])
            if entity is TelegramLink:
                tg_hash = self._eq_val(stmt, "telegram_user_id_hash")
                if tg_hash is None:  # by user: active links only (K2 status)
                    by_user = self._eq_val(stmt, "user_id")
                    rows = [
                        lk
                        for lk in self.store.links.values()
                        if lk.user_id == by_user and lk.unlinked_at is None
                    ]
                    return _ScalarRes(rows)
                rows = [
                    lk for lk in self.store.links.values() if lk.telegram_user_id_hash == tg_hash
                ]
                return _ScalarRes(rows)
            if entity is TelegramGroupConfig:
                chat_hash = self._eq_val(stmt, "telegram_chat_id_hash")
                rows = [
                    g for g in self.store.groups.values() if g.telegram_chat_id_hash == chat_hash
                ]
                return _ScalarRes(rows)
            if entity is User:
                tg_hash = self._eq_val(stmt, "telegram_user_id_hash")
                for lk in self.store.links.values():
                    if lk.telegram_user_id_hash == tg_hash and lk.unlinked_at is None:
                        u = self.store.users.get(lk.user_id)
                        if u is not None and u.status == "active":
                            return _ScalarRes([u])
                return _ScalarRes([])
            if entity is Case:
                uid = self._eq_val(stmt, "user_id")
                cid = self._eq_val(stmt, "id")
                rows = [
                    c
                    for c in self.store.cases.values()
                    if (uid is None or c.user_id == uid) and (cid is None or c.id == cid)
                ]
                return _ScalarRes(rows)
            if entity is EvidenceItem:
                cid = self._eq_val(stmt, "case_id")
                rows = sorted(
                    [it for it in self.store.items.values() if cid is None or it.case_id == cid],
                    key=lambda x: x.seq,
                    reverse=True,
                )
                return _ScalarRes(rows)
        return _ScalarRes([])

    @staticmethod
    def _eq_val(stmt: Any, col_name: str) -> Any:
        for crit in getattr(stmt, "_where_criteria", ()):
            stack = [crit]
            while stack:
                node = stack.pop()
                left = getattr(node, "left", None)
                right = getattr(node, "right", None)
                if getattr(left, "name", None) == col_name and hasattr(right, "value"):
                    return right.value
                stack.extend(getattr(node, "clauses", ()))
        return None


def _tg_update(
    update_id: int,
    *,
    user_id: int = 7001,
    chat_id: int = 7001,
    chat_type: str = "private",
    text: str = "hello",
) -> dict[str, Any]:
    return {
        "update_id": update_id,
        "message": {
            "message_id": update_id,
            "date": 1_800_000_000,
            "chat": {"id": chat_id, "type": chat_type},
            "from": {
                "id": user_id,
                "is_bot": False,
                "first_name": "Synthetic",
                "language_code": "en",
            },
            "text": text,
        },
    }


def _setup(
    tmp_path: Any,
    *,
    llm_enabled: bool = False,
    webhook_secret: str = WEBHOOK_SECRET,
) -> tuple[
    FastAPI, _Store, InMemoryS3, InMemoryRedis, FakeTelegramSession, uuid.UUID, bytes, bytes
]:
    sk = PrivateKey.generate()
    pub_b = bytes(sk.public_key)
    priv_b = bytes(sk)

    uid = uuid.uuid4()
    store = _Store()
    store.users[uid] = User(
        id=uid, pseudonym="synthetic_survivor", tier=1, language="en", status="active"
    )
    store.keybags[uid] = KeyBag(
        user_id=uid,
        public_key=pub_b,
        wrapped_private_key=b"w" * 48,
        kdf_params={"alg": "argon2id13"},
        alt_public_key=pub_b,
        alt_wrapped_private_key=b"a" * 48,
        alt_kdf_params={"alg": "argon2id13"},
    )

    s3 = InMemoryS3()
    redis = InMemoryRedis()
    tg_session = FakeTelegramSession()

    cfg = Settings(
        app_env="test",
        secret_key=SecretStr("s" * 48),
        hmac_pepper=SecretStr("p" * 48),
        stage1_model_dir=str(tmp_path / "no_s1"),
        telegram_bot_token=SecretStr("123456:synthetic-token"),
        telegram_webhook_secret=SecretStr(webhook_secret),
        llm_provider="fake",
        llm_enabled=llm_enabled,
        s3_bucket="zagol-evidence",
        s3_id_bucket="zagol-id-images",
    )
    app = create_app(cfg)
    app.state.rate_limiter = _AllowAll()
    app.state.telegram_bot = Bot(token="123456:synthetic-token", session=tg_session)
    if llm_enabled:
        app.state.llm = LLMGateway(FakeClient(), enabled=True)

    db = _FakeDB(store)
    res = Resources(engine=None, redis=redis, s3=s3, bucket="zagol-evidence")  # type: ignore[arg-type]

    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_redis] = lambda: redis
    app.dependency_overrides[get_resources] = lambda: res
    app.dependency_overrides[optional_principal] = lambda: Principal(
        user_id=uid,
        session_id=uuid.uuid4(),
        tier=1,
        language="en",
        mfa_verified_at=None,
        roles=Roles(),
    )
    return app, store, s3, redis, tg_session, uid, pub_b, priv_b


async def _client(app: FastAPI) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


async def test_webhook_rejects_bad_secrets(tmp_path: Any) -> None:
    app, *_ = _setup(tmp_path)
    upd = _tg_update(1, text="/start")
    async with await _client(app) as c:
        r_bad_path = await c.post(
            "/api/v1/telegram/webhook/wrong-secret",
            json=upd,
            headers={"X-Telegram-Bot-Api-Secret-Token": WEBHOOK_SECRET},
        )
        r_missing_hdr = await c.post(f"/api/v1/telegram/webhook/{WEBHOOK_SECRET}", json=upd)
        r_bad_hdr = await c.post(
            f"/api/v1/telegram/webhook/{WEBHOOK_SECRET}",
            json=upd,
            headers={"X-Telegram-Bot-Api-Secret-Token": "wrong"},
        )
    assert r_bad_path.status_code == 403
    assert r_bad_path.json()["code"] == "webhook_forbidden"
    assert r_missing_hdr.status_code == 403
    assert r_bad_hdr.status_code == 403


@pytest.mark.performance
async def test_linking_forward_seal_roundtrip_unlink_and_canary(
    tmp_path: Any, record_property: Callable[[str, object], None]
) -> None:
    logs = io.StringIO()
    app, store, s3, redis, tg, uid, pub_b, priv_b = _setup(tmp_path, llm_enabled=True)
    configure_logging("DEBUG", stream=logs)
    hdr = {"X-Telegram-Bot-Api-Secret-Token": WEBHOOK_SECRET}
    secret_msg = "Pay me 5000 birr or I post your photos tonight CANARY-TG-9911"

    async with await _client(app) as c:
        # 1. Issue one-time link code from dashboard
        code_resp = await c.post("/api/v1/telegram/link-code")
        assert code_resp.status_code == 200
        code = code_resp.json()["code"]

        # 2. Send /start <code> via recorded Telegram update
        r = await c.post(
            f"/api/v1/telegram/webhook/{WEBHOOK_SECRET}",
            json=_tg_update(10, text=f"/start {code}"),
            headers=hdr,
        )
        assert r.status_code == 200
        assert "not end-to-end encrypted" in tg.sent_messages[-1]["text"]

        # 3. Reusing the same code fails
        await c.post(
            f"/api/v1/telegram/webhook/{WEBHOOK_SECRET}",
            json=_tg_update(11, text=f"/start {code}"),
            headers=hdr,
        )
        assert "invalid or expired" in tg.sent_messages[-1]["text"].lower()

        # 4. Grant deep_check consent and forward abusive message
        store.consents.append(Consent(user_id=uid, purpose="deep_check", state="granted"))
        started = time.perf_counter()
        r_fwd = await c.post(
            f"/api/v1/telegram/webhook/{WEBHOOK_SECRET}",
            json=_tg_update(12, text=secret_msg),
            headers=hdr,
        )
        latency_ms = (time.perf_counter() - started) * 1000
        record_property("telegram_forward_latency_ms", round(latency_ms, 2))
        assert latency_ms < 10_000, f"Telegram reply took {latency_ms:.1f} ms"
        assert r_fwd.status_code == 200, logs.getvalue()
        reply = tg.sent_messages[-1]["text"]
        assert "critical" in reply.lower()
        assert "not end-to-end encrypted" in reply.lower()
        assert "seq #1" in reply

        # Verify S3 ciphertext decrypts ONLY with her private key & holds the plaintext
        assert len(store.items) == 1
        item = next(iter(store.items.values()))
        blob = s3.buckets["zagol-evidence"][item.ciphertext_ref]
        item_key = unseal_with_keypair(
            bytes(item.wrapped_item_key), public_key=pub_b, private_key=priv_b
        )
        aad = build_item_aad(item.id, item.case_id, uid)
        env = json.loads(aead_decrypt(blob, aad=aad, key=item_key).decode("utf-8"))
        assert env["text"] == secret_msg

        # Canary check: NO plaintext in DB, S3 raw bytes, Redis, or logs
        assert "CANARY-TG-9911" not in store.dump_text()
        assert b"CANARY-TG-9911" not in blob
        assert "CANARY-TG-9911" not in redis.dump_text()
        assert "CANARY-TG-9911" not in logs.getvalue()

        # 5. /lang am updates language
        await c.post(
            f"/api/v1/telegram/webhook/{WEBHOOK_SECRET}",
            json=_tg_update(13, text="/lang am"),
            headers=hdr,
        )
        assert store.users[uid].language == "am"

        # 6. /unlink stops sealing
        await c.post(
            f"/api/v1/telegram/webhook/{WEBHOOK_SECRET}",
            json=_tg_update(14, text="/unlink"),
            headers=hdr,
        )
        await c.post(
            f"/api/v1/telegram/webhook/{WEBHOOK_SECRET}",
            json=_tg_update(15, text="I will kill you"),
            headers=hdr,
        )
        assert len(store.items) == 1
        assert "not linked" in tg.sent_messages[-1]["text"].lower()


async def test_group_protection_flags_and_audits_without_content(tmp_path: Any) -> None:
    app, store, _s3, _redis, tg, _uid, _pub, _priv = _setup(tmp_path)
    hdr = {"X-Telegram-Bot-Api-Secret-Token": WEBHOOK_SECRET}
    async with await _client(app) as c:
        code = (await c.post("/api/v1/telegram/link-code")).json()["code"]
        await c.post(
            f"/api/v1/telegram/webhook/{WEBHOOK_SECRET}",
            json=_tg_update(20, user_id=7002, chat_id=7002, text=f"/start {code}"),
            headers=hdr,
        )
        await c.post(
            f"/api/v1/telegram/webhook/{WEBHOOK_SECRET}",
            json=_tg_update(
                21, user_id=7002, chat_id=-100999, chat_type="supergroup", text="/protect medium"
            ),
            headers=hdr,
        )
        assert "flag and notify admins" in tg.sent_messages[-1]["text"].lower()

        await c.post(
            f"/api/v1/telegram/webhook/{WEBHOOK_SECRET}",
            json=_tg_update(
                22,
                user_id=8888,
                chat_id=-100999,
                chat_type="supergroup",
                text="I will kill you tonight GROUP-CANARY-11",
            ),
            headers=hdr,
        )
    assert "flagged message" in tg.sent_messages[-1]["text"].lower()
    assert len(store.audits) >= 1
    assert "GROUP-CANARY-11" not in store.dump_text()


async def test_ingest_endpoint_seals_and_delete_all_erases(tmp_path: Any) -> None:
    logs = io.StringIO()
    app, store, s3, _redis, tg, uid, pub_b, priv_b = _setup(tmp_path)
    configure_logging("DEBUG", stream=logs)
    hdr = {"X-Telegram-Bot-Api-Secret-Token": WEBHOOK_SECRET}
    canaries = Canaries()
    content = "I will kill you " + " ".join(canaries.all().values())
    responses: list[str] = []

    async with await _client(app) as c:
        r = await c.post(
            "/api/v1/ingest",
            json={"text": content},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["seq"] == 1
        assert body["severity"] == "high"
        responses.append(r.text)

        item = next(iter(store.items.values()))
        blob = s3.buckets["zagol-evidence"][item.ciphertext_ref]
        assert not any(value.encode() in blob for value in canaries.all().values())
        item_key = unseal_with_keypair(
            bytes(item.wrapped_item_key), public_key=pub_b, private_key=priv_b
        )
        env = json.loads(
            aead_decrypt(blob, aad=build_item_aad(item.id, item.case_id, uid), key=item_key)
        )
        assert env["text"] == content

        # Link, forward a second canary, then run /delete_all.
        code = (await c.post("/api/v1/telegram/link-code")).json()["code"]
        await c.post(
            f"/api/v1/telegram/webhook/{WEBHOOK_SECRET}",
            json=_tg_update(30, user_id=7003, chat_id=7003, text=f"/start {code}"),
            headers=hdr,
        )
        telegram_content = "I will kill you " + " ".join(canaries.all().values())
        await c.post(
            f"/api/v1/telegram/webhook/{WEBHOOK_SECRET}",
            json=_tg_update(31, user_id=7003, chat_id=7003, text=telegram_content),
            headers=hdr,
        )
        responses.append(tg.sent_messages[-1]["text"])
        sinks = {
            "http": "\n".join(responses),
            "db": store.dump_text(),
            "redis": _redis.dump_text(),
            "object_storage": repr(s3.all_bytes()),
            "logs": logs.getvalue(),
        }
        assert scan(sinks, canaries) == []

        await c.post(
            f"/api/v1/telegram/webhook/{WEBHOOK_SECRET}",
            json=_tg_update(32, user_id=7003, chat_id=7003, text="/delete_all"),
            headers=hdr,
        )
    assert "deleted" in tg.sent_messages[-1]["text"].lower()
    assert any(a.action == "telegram.delete_all" for a in store.audits)
    assert store.cases == {}
    assert store.items == {}
    assert store.links == {}
    assert s3.all_bytes() == []


async def test_app_status_and_unlink_k2(tmp_path: Any) -> None:
    app, store, _s3, _redis, _tg, uid, _pub, _priv = _setup(tmp_path)
    hdr = {"X-Telegram-Bot-Api-Secret-Token": WEBHOOK_SECRET}
    async with await _client(app) as c:
        st = (await c.get("/api/v1/telegram/status")).json()
        assert st["linked"] is False
        assert st["linked_at"] is None
        code = (await c.post("/api/v1/telegram/link-code")).json()["code"]
        await c.post(
            f"/api/v1/telegram/webhook/{WEBHOOK_SECRET}",
            json=_tg_update(30, text=f"/start {code}"),
            headers=hdr,
        )
        st = (await c.get("/api/v1/telegram/status")).json()
        assert st["linked"] is True  # linked_at is set by the real DB default
        assert set(st) == {"linked", "linked_at", "bot_username"}  # no Telegram id leaves
        r = await c.post("/api/v1/telegram/unlink")
        assert r.status_code == 200
        assert r.json() == {"unlinked": 1}
        assert (await c.get("/api/v1/telegram/status")).json()["linked"] is False
        assert any(a.action == "telegram.unlink" and a.actor_id == uid for a in store.audits)

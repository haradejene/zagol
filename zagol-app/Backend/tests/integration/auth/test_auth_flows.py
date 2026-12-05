"""S4: login paths, replay, brute force, refresh rotation, CSRF, panic, tiers, consent, key bag,
account deletion, and no phone number or token in any log line."""

from __future__ import annotations

import base64
import secrets
import time
import uuid
from datetime import UTC, datetime, timedelta

import anyio
import httpx
import pytest
from fastapi import Depends
from freezegun import freeze_time
from sqlalchemy import select, text, update

from app.auth.consent import require_consent
from app.auth.rbac import Principal, Roles, require_org_role, require_super_admin, require_user
from app.auth.rbac import require_verified as verified_dep
from app.auth.sessions import ACCESS_COOKIE, REFRESH_COOKIE
from app.core.storage import user_prefix
from app.db.models import AuditLog, Session, User
from app.db.session import create_engine
from app.workers.retention import sweep_expired_sessions
from tests.helpers.telegram import signed_payload
from tests.integration.auth.conftest import Api, csrf
from tests.privacy.canary import Canaries
from tests.privacy.erasure import assert_user_erased, dump_db_text, dump_redis

pytestmark = pytest.mark.integration


def new_secret() -> str:
    return base64.urlsafe_b64encode(secrets.token_bytes(32)).decode().rstrip("=")


async def otp_code(c: httpx.AsyncClient, phone: str) -> str:
    out = (await c.get("/api/v1/dev/outbox")).json()
    text_ = [m["text"] for m in out if m["to"] == phone][-1]
    return next(w for w in text_.split() if w.rstrip(".").isdigit() and len(w.rstrip(".")) == 6)[:6]


def tg_id() -> int:
    return secrets.randbelow(10**9) + 10**9


# ---------------------------------------------------------------- Telegram


async def test_telegram_login_and_same_user_next_time(api: Api) -> None:
    tid = tg_id()
    async with api.client() as c:
        r = await c.post("/api/v1/auth/telegram", json=signed_payload(tid, first_name="Synthetic"))
        assert r.status_code == 200, r.text
        me = r.json()
        assert me["login_kinds"] == ["telegram"]
        assert me["tier"] == 1
        assert me["pseudonym"].startswith("Zagol-")
        assert (await c.get("/api/v1/me")).json()["id"] == me["id"]
    async with api.client() as c2:
        p = signed_payload(tid, auth_date=int(time.time()) - 5)
        assert (await c2.post("/api/v1/auth/telegram", json=p)).json()["id"] == me["id"]


async def test_telegram_replay_and_bad_payloads_fail(api: Api) -> None:
    payload = signed_payload(tg_id())
    async with api.client() as c:
        assert (await c.post("/api/v1/auth/telegram", json=payload)).status_code == 200
    async with api.client() as attacker:
        r = await attacker.post("/api/v1/auth/telegram", json=payload)
        assert r.status_code == 401
        assert r.json()["code"] == "telegram_replayed"
        stale = signed_payload(tg_id(), auth_date=int(time.time()) - 3600)
        assert (await attacker.post("/api/v1/auth/telegram", json=stale)).json()["code"] == (
            "telegram_auth_expired"
        )
        forged = {**signed_payload(tg_id()), "id": 1}
        assert (await attacker.post("/api/v1/auth/telegram", json=forged)).status_code == 401


# ---------------------------------------------------------------- OTP


async def test_otp_login(api: Api) -> None:
    phone = Canaries().phone
    async with api.client() as c:
        r = await c.post("/api/v1/auth/otp/request", json={"phone": phone})
        assert r.status_code == 202
        code = await otp_code(c, phone)
        r = await c.post("/api/v1/auth/otp/verify", json={"phone": phone, "code": code})
        assert r.status_code == 200, r.text
        assert r.json()["login_kinds"] == ["phone"]
        # A code works once.
        again = await c.post("/api/v1/auth/otp/verify", json={"phone": phone, "code": code})
        assert again.status_code == 401


async def test_otp_brute_force_is_blocked(api: Api) -> None:
    phone = Canaries().phone
    async with api.client() as c:
        await c.post("/api/v1/auth/otp/request", json={"phone": phone})
        code = await otp_code(c, phone)
        wrong = f"{(int(code) + 1) % 10**6:06d}"
        statuses = [
            (await c.post("/api/v1/auth/otp/verify", json={"phone": phone, "code": wrong}))
            for _ in range(5)
        ]
        assert [r.status_code for r in statuses[:4]] == [401] * 4
        assert statuses[4].status_code == 429
        assert statuses[4].json()["code"] == "too_many_attempts"
        # Even the right code is refused while locked, and the challenge was burned.
        r = await c.post("/api/v1/auth/otp/verify", json={"phone": phone, "code": code})
        assert r.status_code == 429
        assert int(r.headers["retry-after"]) > 0


async def test_otp_requests_limited_per_number(api: Api) -> None:
    phone = Canaries().phone
    async with api.client() as c:
        codes = [
            (await c.post("/api/v1/auth/otp/request", json={"phone": phone})).status_code
            for _ in range(4)
        ]
    assert codes == [202, 202, 202, 429]


# ---------------------------------------------------------------- code-only accounts


async def test_code_account_register_login_and_lockout(api: Api) -> None:
    secret = new_secret()
    async with api.client() as c:
        r = await c.post("/api/v1/auth/code/register", json={"secret": secret})
        assert r.status_code == 201, r.text
        account_code = r.json()["account_code"]
        assert r.json()["login_kinds"] == ["code"]
    async with api.client() as c:
        ok = await c.post("/api/v1/auth/code/login",
                          json={"account_code": account_code, "secret": secret})  # fmt: skip
        assert ok.status_code == 200
        bad = {"account_code": account_code, "secret": new_secret()}
        results = [(await c.post("/api/v1/auth/code/login", json=bad)).status_code
                   for _ in range(5)]  # fmt: skip
        assert results == [401, 401, 401, 401, 401]
        locked = await c.post("/api/v1/auth/code/login",
                              json={"account_code": account_code, "secret": secret})  # fmt: skip
        assert locked.status_code == 429
        unknown = {"account_code": "0000-0000-0000-0000", "secret": secret}
        r = await c.post("/api/v1/auth/code/login", json=unknown)
        assert r.json()["code"] == "invalid_credentials"  # same answer as a wrong secret


# ---------------------------------------------------------------- sessions


async def login(api: Api, c: httpx.AsyncClient) -> dict[str, object]:
    r = await c.post("/api/v1/auth/telegram", json=signed_payload(tg_id()))
    assert r.status_code == 200, r.text
    body: dict[str, object] = r.json()
    return body


async def test_refresh_rotation_prevents_reuse(api: Api) -> None:
    async with api.client() as c, api.client() as thief:
        await login(api, c)
        old_access = c.cookies.get(ACCESS_COOKIE)
        old_refresh = c.cookies.get(REFRESH_COOKIE, path="/api/v1/auth")
        r = await c.post("/api/v1/auth/refresh", headers=csrf(c))
        assert r.status_code == 204, r.text
        assert c.cookies.get(ACCESS_COOKIE) != old_access
        assert (await c.get("/api/v1/me")).status_code == 200  # new tokens work

        # The thief replays the rotated-out refresh token.
        thief.cookies.set(REFRESH_COOKIE, old_refresh or "", path="/api/v1/auth")
        r = await thief.post("/api/v1/auth/refresh", headers=csrf(c))
        assert r.status_code == 401
        assert r.json()["code"] == "refresh_reused"
        # Reuse revoked the whole session: the legitimate new tokens are dead too.
        assert (await c.get("/api/v1/me")).status_code == 401
        assert (await c.post("/api/v1/auth/refresh", headers=csrf(c))).status_code == 401
        thief.cookies.set(ACCESS_COOKIE, old_access or "")
        assert (await thief.get("/api/v1/me")).status_code == 401


async def test_refresh_needs_csrf_and_idle_expiry(api: Api) -> None:
    async with api.client() as c:
        await login(api, c)
        assert (await c.post("/api/v1/auth/refresh")).status_code == 403
        async with api.app.state.sessionmaker() as db:
            await db.execute(update(Session).values(last_seen_at=datetime(2020, 1, 1, tzinfo=UTC)))
            await db.commit()
        r = await c.post("/api/v1/auth/refresh", headers=csrf(c))
        assert r.json()["code"] == "session_expired"


async def test_bearer_jwt_is_not_an_authentication_token(api: Api) -> None:
    async with api.client() as c:
        response = await c.get(
            "/api/v1/me",
            headers={"Authorization": "Bearer eyJhbGciOiJub25lIn0.eyJzdWIiOiJzeW50aGV0aWMifQ."},
        )

    assert response.status_code == 401


async def test_expired_and_old_revoked_sessions_are_purged_with_frozen_time(api: Api) -> None:
    now = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
    with freeze_time(now):
        async with api.client() as c:
            me = await login(api, c)
            user_id = uuid.UUID(me["id"])

        async with api.app.state.sessionmaker() as db:
            expired = await db.scalar(select(Session).where(Session.user_id == user_id))
            assert expired is not None
            expired.created_at = now - timedelta(days=40)
            expired.expires_at = now - timedelta(seconds=1)

            old_revoked_id, recent_revoked_id, active_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
            db.add_all(
                [
                    Session(
                        id=old_revoked_id,
                        user_id=user_id,
                        token_hash=secrets.token_bytes(32),
                        refresh_hash=secrets.token_bytes(32),
                        access_expires_at=now + timedelta(days=1),
                        created_at=now - timedelta(days=40),
                        last_seen_at=now - timedelta(days=31),
                        expires_at=now + timedelta(days=20),
                        revoked_at=now - timedelta(days=31),
                    ),
                    Session(
                        id=recent_revoked_id,
                        user_id=user_id,
                        token_hash=secrets.token_bytes(32),
                        refresh_hash=secrets.token_bytes(32),
                        access_expires_at=now + timedelta(days=1),
                        created_at=now - timedelta(days=10),
                        last_seen_at=now - timedelta(days=9),
                        expires_at=now + timedelta(days=20),
                        revoked_at=now - timedelta(days=29),
                    ),
                    Session(
                        id=active_id,
                        user_id=user_id,
                        token_hash=secrets.token_bytes(32),
                        refresh_hash=secrets.token_bytes(32),
                        access_expires_at=now + timedelta(days=1),
                        created_at=now - timedelta(days=10),
                        last_seen_at=now,
                        expires_at=now + timedelta(days=20),
                    ),
                ]
            )
            await db.commit()

        assert await sweep_expired_sessions({"sessionmaker": api.app.state.sessionmaker}) == 2
        async with api.app.state.sessionmaker() as db:
            remaining = set(
                (
                    await db.scalars(
                        select(Session.id).where(
                            Session.user_id == user_id,
                            Session.id.in_([recent_revoked_id, active_id]),
                        )
                    )
                ).all()
            )
        assert remaining == {recent_revoked_id, active_id}


async def test_csrf_required_for_unsafe_methods(api: Api) -> None:
    async with api.client() as c:
        await login(api, c)
        r = await c.post("/api/v1/auth/logout")
        assert r.status_code == 403
        assert r.json()["code"] == "csrf_failed"
        assert (await c.post("/api/v1/auth/logout", headers=csrf(c))).status_code == 204
        assert (await c.get("/api/v1/me")).status_code == 401


async def test_panic_revokes_every_device_and_deletes_nothing(api: Api) -> None:
    tid = tg_id()
    # One clock read: two distinct auth_dates even if a second boundary passes between logins
    # (identical payloads would be rejected by the replay guard).
    now = int(time.time())
    async with api.client() as phone, api.client("Windows synthetic") as laptop:
        await phone.post("/api/v1/auth/telegram", json=signed_payload(tid, auth_date=now))
        await laptop.post("/api/v1/auth/telegram", json=signed_payload(tid, auth_date=now - 1))
        sessions = (await laptop.get("/api/v1/me/sessions")).json()
        assert {s["device_label"] for s in sessions} == {"Android", "Windows"}
        uid = (await phone.get("/api/v1/me")).json()["id"]
        assert (await phone.post("/api/v1/auth/panic", headers=csrf(phone))).status_code == 204
        assert (await phone.get("/api/v1/me")).status_code == 401
        assert (await laptop.get("/api/v1/me")).status_code == 401
    async with api.app.state.sessionmaker() as db:
        assert await db.get(User, uuid.UUID(uid)) is not None  # account and data remain


# ---------------------------------------------------------------- tiers, roles, consent


async def test_tier_and_role_gates(api: Api) -> None:
    app = api.app

    @app.get("/api/v1/t/safety", dependencies=[Depends(require_user)])
    async def safety() -> dict[str, bool]:
        return {"ok": True}

    @app.get("/api/v1/t/community", dependencies=[Depends(verified_dep)])
    async def community() -> dict[str, bool]:
        return {"ok": True}

    @app.get("/api/v1/t/orgs/{org_id}/inbox", dependencies=[Depends(require_org_role("manager"))])
    async def inbox(org_id: uuid.UUID) -> dict[str, bool]:
        return {"ok": True}

    @app.get("/api/v1/t/super", dependencies=[Depends(require_super_admin)])
    async def sup() -> dict[str, bool]:
        return {"ok": True}

    org = uuid.uuid4()

    async def resolver(db: object, user_id: uuid.UUID) -> Roles:
        return Roles(org_roles={org: "manager"}, super_admin=True)

    async with api.client() as anon:
        assert (await anon.get("/api/v1/t/safety")).status_code == 401
    async with api.client() as c:
        me = await login(api, c)
        assert (await c.get("/api/v1/t/safety")).status_code == 200  # Tier 1 is enough
        r = await c.get("/api/v1/t/community")
        assert (r.status_code, r.json()["code"]) == (403, "verification_required")
        assert (await c.get(f"/api/v1/t/orgs/{org}/inbox")).json()["code"] == "org_forbidden"

        app.state.role_resolver = resolver
        assert (await c.get(f"/api/v1/t/orgs/{uuid.uuid4()}/inbox")).status_code == 403
        assert (await c.get(f"/api/v1/t/orgs/{org}/inbox")).json()["code"] == "mfa_required"
        assert (await c.get("/api/v1/t/super")).json()["code"] == "mfa_required"
        async with app.state.sessionmaker() as db:
            await db.execute(update(Session).where(Session.user_id == uuid.UUID(str(me["id"])))
                             .values(mfa_verified_at=datetime.now(UTC)))  # fmt: skip
            await db.execute(update(User).where(User.id == uuid.UUID(str(me["id"]))).values(tier=2))
            await db.commit()
        assert (await c.get(f"/api/v1/t/orgs/{org}/inbox")).status_code == 200
        assert (await c.get("/api/v1/t/super")).status_code == 200
        assert (await c.get("/api/v1/t/community")).status_code == 200


async def test_consent_record_revoke_and_require(api: Api) -> None:
    @api.app.post("/api/v1/t/deep")
    async def deep(_: Principal = Depends(require_consent("deep_check"))) -> dict[str, bool]:  # noqa: B008
        return {"ok": True}

    async with api.client() as c:
        await login(api, c)
        r = await c.post("/api/v1/t/deep", headers=csrf(c))
        assert (r.status_code, r.json()["code"], r.json()["purpose"]) == (
            403, "consent_required", "deep_check")  # fmt: skip
        grant = {"purpose": "deep_check", "granted": True}
        assert (await c.post("/api/v1/me/consents", json=grant, headers=csrf(c))).json()[
            "granted"
        ] == ["deep_check"]
        assert (await c.post("/api/v1/t/deep", headers=csrf(c))).status_code == 200
        await c.post("/api/v1/me/consents", json={**grant, "granted": False}, headers=csrf(c))
        assert (await c.post("/api/v1/t/deep", headers=csrf(c))).status_code == 403


# ---------------------------------------------------------------- key bag


def slot() -> dict[str, object]:
    b64 = lambda n: base64.urlsafe_b64encode(secrets.token_bytes(n)).decode().rstrip("=")  # noqa: E731
    return {"public_key": b64(32), "wrapped_private_key": b64(72),
            "kdf_params": {"alg": "argon2id13", "opslimit": 3, "memlimit": 268435456,
                           "salt": b64(16)}}  # fmt: skip


async def test_keybag_put_get_and_version_conflict(api: Api) -> None:
    async with api.client() as c:
        await login(api, c)
        assert (await c.get("/api/v1/me/keybag")).status_code == 404
        bag = {"primary": slot(), "alternate": slot(), "expected_version": 0}
        r = await c.put("/api/v1/me/keybag", json=bag, headers=csrf(c))
        assert r.status_code == 200, r.text
        got = (await c.get("/api/v1/me/keybag")).json()
        assert got["version"] == 1
        assert got["primary"] == bag["primary"]
        assert set(got["primary"]) == set(got["alternate"])  # identical shape (G7)
        stale = await c.put("/api/v1/me/keybag", json=bag, headers=csrf(c))
        assert (stale.status_code, stale.json()["code"]) == (409, "keybag_version_conflict")


# ---------------------------------------------------------------- deletion and privacy


async def test_delete_me_leaves_no_rows_or_blobs(api: Api) -> None:
    s = api.settings
    async with api.client() as c:
        me = await login(api, c)
        uid = uuid.UUID(str(me["id"]))
        bag = {"primary": slot(), "alternate": slot(), "expected_version": 0}
        await c.put("/api/v1/me/keybag", headers=csrf(c), json=bag)
        await c.post("/api/v1/me/consents", headers=csrf(c),
                     json={"purpose": "insights", "granted": True})  # fmt: skip
        s3 = api.resources.s3
        for bucket in (s.s3_bucket, s.s3_id_bucket):
            for i in range(3):
                await anyio.to_thread.run_sync(lambda b=bucket, i=i: s3.put_object(
                    Bucket=b, Key=f"{user_prefix(uid)}blob-{i}", Body=b"ciphertext"))  # fmt: skip
        assert (await c.request("DELETE", "/api/v1/me", headers=csrf(c),
                                json={"confirm": True})).status_code == 204  # fmt: skip
        assert (await c.get("/api/v1/me")).status_code == 401

    owner = create_engine(s.database_url, role=None)
    try:
        await assert_user_erased(owner, s3, [s.s3_bucket, s.s3_id_bucket], uid)
    finally:
        await owner.dispose()
    async with api.app.state.sessionmaker() as db:
        actions = set((await db.execute(
            select(AuditLog.action).where(AuditLog.actor_id == uid))).scalars())  # fmt: skip
    assert "account.delete" in actions  # audit keeps only the pseudonymous id (C3)


async def _owner_dump(api: Api) -> str:
    owner = create_engine(api.settings.database_url, role=None)  # full dump, like pg_dump
    try:
        return await dump_db_text(owner)
    finally:
        await owner.dispose()


async def test_no_phone_code_token_or_name_in_logs_db_or_redis(api: Api) -> None:
    k = Canaries()
    phone = k.phone
    async with api.client() as c:
        await c.post("/api/v1/auth/otp/request", json={"phone": phone})
        code = await otp_code(c, phone)
        await c.post("/api/v1/auth/otp/verify", json={"phone": phone, "code": "000000"})
        await c.post("/api/v1/auth/otp/verify", json={"phone": phone, "code": code})
        tokens = [c.cookies.get(ACCESS_COOKIE), c.cookies.get(REFRESH_COOKIE, path="/api/v1/auth")]
        await c.post("/api/v1/auth/refresh", headers=csrf(c))
        tokens += [c.cookies.get(ACCESS_COOKIE), c.cookies.get(REFRESH_COOKIE, path="/api/v1/auth")]
    async with api.client() as t:
        p = signed_payload(tg_id(), first_name=k.message, username=k.handle.lstrip("@"))
        await t.post("/api/v1/auth/telegram", json=p)
        await t.post("/api/v1/auth/telegram", json=p)  # replay, logged as a failure
        tokens.append(t.cookies.get(ACCESS_COOKIE))

    sinks = {
        "logs": api.logs.getvalue(),
        "db": await _owner_dump(api),
        "redis": await dump_redis(api.resources.redis),
    }
    assert sinks["logs"], "no logs captured"
    secrets_ = {"phone": phone, "phone_local": "0" + phone[4:], "otp": code,
                "tg_name": k.message, "tg_handle": k.handle.lstrip("@")}  # fmt: skip
    secrets_.update({f"token{i}": tok for i, tok in enumerate(tokens) if tok})
    for sink, hay in sinks.items():
        for name, needle in secrets_.items():
            if name == "otp" and sink == "db":
                continue  # 6 digits can appear by chance inside hashes/uuids rendered as text
            assert needle not in hay, f"{name} found in {sink}"
    async with api.resources.engine.connect() as conn:  # only the HMAC is stored
        n = await conn.execute(text("SELECT count(*) FROM auth_identities WHERE kind='phone'"))
        assert n.scalar_one() >= 1

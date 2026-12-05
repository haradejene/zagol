"""Opaque cookie sessions with rotating refresh tokens (plan 000 decision 3; no JWT).

Cookies:
- `zagol_session`: access token, httpOnly, short-lived (ACCESS_TTL_S).
- `zagol_refresh`: refresh token, httpOnly, path-scoped to the refresh endpoint, rotated on use.
- `zagol_csrf`: readable by JS; unsafe requests must echo it in `X-CSRF-Token`.

Rotation: each refresh issues new access and refresh tokens; the old refresh hash moves to
`prev_refresh_hash`. Presenting a rotated-out refresh token again means theft or replay: the whole
session is revoked. Sessions also expire after SESSION_IDLE_DAYS without a refresh (FR-AUTH-1).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from fastapi import Response
from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.tokens import csrf_token, new_token, token_hash
from app.core.ids import new_id
from app.core.settings import Settings
from app.core.time import utcnow
from app.db.models import Session, User

ACCESS_COOKIE = "zagol_session"
REFRESH_COOKIE = "zagol_refresh"
CSRF_COOKIE = "zagol_csrf"
CSRF_HEADER = "x-csrf-token"
REFRESH_PATH = "/api/v1/auth"


@dataclass(frozen=True, slots=True)
class Issued:
    session_id: uuid.UUID
    access: str
    refresh: str
    csrf: str
    access_expires_at: datetime
    expires_at: datetime


class SessionError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def device_label(user_agent: str | None) -> str:
    """Coarse, server-derived label (never user text, never the full UA)."""
    ua = (user_agent or "").lower()
    for needle, label in (("android", "Android"), ("iphone", "iPhone"), ("ipad", "iPad"),
                          ("windows", "Windows"), ("mac os", "Mac"), ("linux", "Linux"),
                          ("telegram", "Telegram")):  # fmt: skip
        if needle in ua:
            return label
    return "Other"


async def create(
    db: AsyncSession, user_id: uuid.UUID, *, key: bytes, settings: Settings, ua: str | None
) -> Issued:
    now = utcnow()
    access, refresh = new_token(), new_token()
    sid = new_id()
    row = Session(
        id=sid,
        user_id=user_id,
        token_hash=token_hash(key, access),
        refresh_hash=token_hash(key, refresh),
        access_expires_at=now + timedelta(seconds=settings.access_ttl_s),
        expires_at=now + timedelta(days=settings.session_ttl_days),
        last_seen_at=now,
        created_at=now,
        device_label=device_label(ua),
    )
    db.add(row)
    await db.flush()
    return Issued(sid, access, refresh, csrf_token(key, sid), row.access_expires_at, row.expires_at)


async def rotate(db: AsyncSession, refresh: str, *, key: bytes, settings: Settings) -> Issued:
    now = utcnow()
    h = token_hash(key, refresh)
    row = (
        await db.execute(
            select(Session)
            .where(or_(Session.refresh_hash == h, Session.prev_refresh_hash == h))
            .with_for_update()
        )
    ).scalar_one_or_none()
    if row is None:
        raise SessionError("invalid_refresh")
    if row.prev_refresh_hash == h and row.refresh_hash != h:
        row.revoked_at = row.revoked_at or now  # reuse of a rotated-out token: kill the session
        await db.flush()
        raise SessionError("refresh_reused")
    idle_limit = row.last_seen_at + timedelta(days=settings.session_idle_days)
    if row.revoked_at is not None or row.expires_at <= now or idle_limit <= now:
        raise SessionError("session_expired")
    access, new_refresh = new_token(), new_token()
    row.prev_refresh_hash = row.refresh_hash
    row.refresh_hash = token_hash(key, new_refresh)
    row.token_hash = token_hash(key, access)
    row.access_expires_at = now + timedelta(seconds=settings.access_ttl_s)
    row.last_seen_at = now
    await db.flush()
    return Issued(
        row.id, access, new_refresh, csrf_token(key, row.id), row.access_expires_at, row.expires_at
    )


async def authenticate(db: AsyncSession, access: str, *, key: bytes) -> tuple[Session, User] | None:
    now = utcnow()
    found = (
        await db.execute(
            select(Session, User)
            .join(User, User.id == Session.user_id)
            .where(
                Session.token_hash == token_hash(key, access),
                Session.revoked_at.is_(None),
                Session.access_expires_at > now,
                Session.expires_at > now,
            )
        )
    ).first()
    return (found[0], found[1]) if found else None


async def revoke(db: AsyncSession, user_id: uuid.UUID, session_id: uuid.UUID) -> bool:
    res = await db.execute(
        update(Session)
        .where(Session.id == session_id, Session.user_id == user_id, Session.revoked_at.is_(None))
        .values(revoked_at=utcnow())
    )
    return bool(getattr(res, "rowcount", 0))


async def revoke_all(db: AsyncSession, user_id: uuid.UUID) -> int:
    res = await db.execute(
        update(Session)
        .where(Session.user_id == user_id, Session.revoked_at.is_(None))
        .values(revoked_at=utcnow())
    )
    return int(getattr(res, "rowcount", 0))


def set_cookies(response: Response, issued: Issued, *, secure: bool) -> None:
    common = {"secure": secure, "samesite": "lax"}
    response.set_cookie(
        ACCESS_COOKIE, issued.access, httponly=True, path="/",
        expires=issued.access_expires_at, **common,  # type: ignore[arg-type]
    )  # fmt: skip
    response.set_cookie(
        REFRESH_COOKIE, issued.refresh, httponly=True, path=REFRESH_PATH,
        expires=issued.expires_at, **common,  # type: ignore[arg-type]
    )  # fmt: skip
    response.set_cookie(
        CSRF_COOKIE, issued.csrf, httponly=False, path="/",
        expires=issued.expires_at, **common,  # type: ignore[arg-type]
    )  # fmt: skip


def clear_cookies(response: Response, *, secure: bool) -> None:
    for name, path in ((ACCESS_COOKIE, "/"), (REFRESH_COOKIE, REFRESH_PATH), (CSRF_COOKIE, "/")):
        response.delete_cookie(name, path=path, secure=secure, samesite="lax")

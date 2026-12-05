"""One-time Telegram account linking (FR-TG-1) and unlink/deletion hooks (FR-TG-7)."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from typing import Final

from redis.asyncio import Redis
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.tokens import identifier_hash
from app.core.ids import new_id
from app.core.time import utcnow
from app.db.models.telegram import TelegramLink
from app.db.models.users import User
from app.telegram.ingest import encrypt_chat_id

LINK_CODE_TTL_S: Final = 600
_CODE_ALPHABET: Final = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def _code_redis_key(pepper: bytes, code: str) -> str:
    norm = code.strip().upper().replace("-", "")
    digest = hmac.new(pepper, b"tg_link:" + norm.encode("ascii"), hashlib.sha256).hexdigest()
    return f"tg_link:{digest}"


async def issue_link_code(
    redis: Redis, pepper: bytes, user_id: uuid.UUID, *, ttl_s: int = LINK_CODE_TTL_S
) -> str:
    """Create a one-time link code in Redis (stores user_id only, never content)."""
    raw = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(8))
    code = f"{raw[:4]}-{raw[4:]}"
    await redis.set(_code_redis_key(pepper, code), str(user_id), ex=ttl_s)
    return code


async def consume_link_code(
    redis: Redis,
    db: AsyncSession,
    *,
    pepper: bytes,
    secret_key: bytes,
    code: str,
    telegram_user_id: int,
    chat_id: int,
) -> TelegramLink | None:
    """Validate and consume a one-time link code, creating or updating `telegram_links`."""
    key = _code_redis_key(pepper, code)
    val = await redis.get(key)
    if val is None:
        return None
    await redis.delete(key)

    user_id_str = val.decode("ascii") if isinstance(val, bytes) else str(val)
    try:
        user_id = uuid.UUID(user_id_str)
    except ValueError:
        return None

    tg_hash = identifier_hash(pepper, "telegram", str(telegram_user_id))
    chat_ct = encrypt_chat_id(chat_id, secret_key)

    existing = await db.scalar(
        select(TelegramLink).where(TelegramLink.telegram_user_id_hash == tg_hash)
    )
    if existing is not None:
        existing.user_id = user_id
        existing.chat_id_ct = chat_ct
        existing.unlinked_at = None
        await db.flush()
        return existing

    link = TelegramLink(
        id=new_id(),
        user_id=user_id,
        telegram_user_id_hash=tg_hash,
        chat_id_ct=chat_ct,
    )
    db.add(link)
    await db.flush()
    return link


async def find_linked_user(db: AsyncSession, pepper: bytes, telegram_user_id: int) -> User | None:
    tg_hash = identifier_hash(pepper, "telegram", str(telegram_user_id))
    return await db.scalar(
        select(User)
        .join(TelegramLink, TelegramLink.user_id == User.id)
        .where(
            TelegramLink.telegram_user_id_hash == tg_hash,
            TelegramLink.unlinked_at.is_(None),
            User.status == "active",
        )
    )


async def unlink_telegram_user(db: AsyncSession, pepper: bytes, telegram_user_id: int) -> bool:
    tg_hash = identifier_hash(pepper, "telegram", str(telegram_user_id))
    res = await db.execute(
        update(TelegramLink)
        .where(TelegramLink.telegram_user_id_hash == tg_hash, TelegramLink.unlinked_at.is_(None))
        .values(unlinked_at=utcnow())
    )
    return bool(getattr(res, "rowcount", 0))


async def delete_links_for_user(db: AsyncSession, user_id: uuid.UUID) -> int:
    """Deletion hook called by `DELETE /me` and `/delete_all`."""
    res = await db.execute(delete(TelegramLink).where(TelegramLink.user_id == user_id))
    return int(getattr(res, "rowcount", 0) or 0)


async def link_status_for_user(db: AsyncSession, user_id: uuid.UUID) -> TelegramLink | None:
    """Her most recent active link, if any (K2). Carries no Telegram id in clear."""
    return await db.scalar(
        select(TelegramLink)
        .where(TelegramLink.user_id == user_id, TelegramLink.unlinked_at.is_(None))
        .order_by(TelegramLink.linked_at.desc())
        .limit(1)
    )


async def unlink_user(db: AsyncSession, user_id: uuid.UUID) -> int:
    """Unlink every active Telegram link of this user (app-side unlink, FR-TG-7)."""
    res = await db.execute(
        update(TelegramLink)
        .where(TelegramLink.user_id == user_id, TelegramLink.unlinked_at.is_(None))
        .values(unlinked_at=utcnow())
    )
    return int(getattr(res, "rowcount", 0) or 0)

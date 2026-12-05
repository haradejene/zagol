"""Account service: find-or-create by identity, code-only accounts, profile, deletion."""

from __future__ import annotations

import base64
import secrets
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

import anyio
import nacl.exceptions
import nacl.pwhash
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.tokens import identifier_hash
from app.core.ids import new_id
from app.core.storage import delete_prefix, user_prefix
from app.core.time import utcnow
from app.db.models import AuthIdentity, User

_CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_PROFILES = {
    "moderate": (nacl.pwhash.argon2id.OPSLIMIT_MODERATE, nacl.pwhash.argon2id.MEMLIMIT_MODERATE),
    "interactive": (
        nacl.pwhash.argon2id.OPSLIMIT_INTERACTIVE,
        nacl.pwhash.argon2id.MEMLIMIT_INTERACTIVE,
    ),
    "min": (nacl.pwhash.argon2id.OPSLIMIT_MIN, nacl.pwhash.argon2id.MEMLIMIT_MIN),
}

# Deletion hooks registered by later slices (e.g. S10 unlinks Telegram). Each gets the user id.
DeletionHook = Callable[[AsyncSession, uuid.UUID], Awaitable[None]]


def new_pseudonym() -> str:
    return "Zagol-" + "".join(secrets.choice(_CROCKFORD) for _ in range(6))


async def find_or_create(
    db: AsyncSession, *, kind: str, ident_hash: bytes, language: str = "en"
) -> tuple[User, bool]:
    """Return (user, created). New users are Tier 1 with a random pseudonym (FR-REG-3)."""
    found = (
        await db.execute(
            select(User)
            .join(AuthIdentity, AuthIdentity.user_id == User.id)
            .where(AuthIdentity.kind == kind, AuthIdentity.identifier_hash == ident_hash)
        )
    ).scalar_one_or_none()
    if found is not None:
        return found, False
    user = User(id=new_id(), pseudonym=new_pseudonym(), tier=1, language=language)
    db.add(user)
    await db.flush()
    db.add(
        AuthIdentity(user_id=user.id, kind=kind, identifier_hash=ident_hash, verified_at=utcnow())
    )
    await db.flush()
    return user, True


# ---------------------------------------------------------------- code-only accounts (FR-REG-2)


def new_account_code() -> str:
    """80-bit random account code, Crockford base32, grouped: XXXX-XXXX-XXXX-XXXX."""
    raw = "".join(secrets.choice(_CROCKFORD) for _ in range(16))
    return "-".join(raw[i : i + 4] for i in range(0, 16, 4))


def normalize_account_code(code: str) -> str:
    cleaned = code.upper().replace("-", "").replace(" ", "")
    cleaned = cleaned.replace("O", "0").replace("I", "1").replace("L", "1")
    if len(cleaned) != 16 or any(c not in _CROCKFORD for c in cleaned):
        raise ValueError("invalid account code")
    return "-".join(cleaned[i : i + 4] for i in range(0, 16, 4))


def decode_secret(secret_b64: str) -> bytes:
    """The client-derived secret: base64url, 32-64 bytes. The server never sees the PIN."""
    raw = base64.urlsafe_b64decode(secret_b64 + "=" * (-len(secret_b64) % 4))
    if not 32 <= len(raw) <= 64:
        raise ValueError("secret must be 32-64 bytes")
    return raw


async def hash_secret(secret: bytes, profile: str) -> str:
    ops, mem = _PROFILES[profile]
    out: bytes = await anyio.to_thread.run_sync(
        lambda: nacl.pwhash.argon2id.str(secret, opslimit=ops, memlimit=mem)
    )
    return out.decode()


_DUMMY_HASH: dict[str, str] = {}


async def verify_secret(stored: str | None, secret: bytes, profile: str) -> bool:
    """Constant-ish time: an unknown account still pays for one argon2id verification."""
    if stored is None:
        if profile not in _DUMMY_HASH:
            _DUMMY_HASH[profile] = await hash_secret(secrets.token_bytes(32), profile)
        stored = _DUMMY_HASH[profile]
        secret = secret + b"\x00"  # never matches

    def _check() -> bool:
        try:
            return bool(nacl.pwhash.verify(stored.encode(), secret))
        except nacl.exceptions.InvalidkeyError:
            return False

    ok: bool = await anyio.to_thread.run_sync(_check)
    return ok


@dataclass(frozen=True, slots=True)
class CodeAccount:
    user: User
    account_code: str


async def register_code_account(
    db: AsyncSession, *, pepper: bytes, secret: bytes, profile: str, language: str
) -> CodeAccount:
    code = new_account_code()
    user = User(id=new_id(), pseudonym=new_pseudonym(), tier=1, language=language)
    db.add(user)
    await db.flush()
    db.add(
        AuthIdentity(
            user_id=user.id,
            kind="code",
            identifier_hash=identifier_hash(pepper, "code", code),
            secret_hash=await hash_secret(secret, profile),
            verified_at=utcnow(),
        )
    )
    await db.flush()
    return CodeAccount(user, code)


async def code_login(
    db: AsyncSession, *, pepper: bytes, account_code: str, secret: bytes, profile: str
) -> User | None:
    row = (
        await db.execute(
            select(AuthIdentity, User)
            .join(User, User.id == AuthIdentity.user_id)
            .where(
                AuthIdentity.kind == "code",
                AuthIdentity.identifier_hash == identifier_hash(pepper, "code", account_code),
            )
        )
    ).first()
    stored = row[0].secret_hash if row else None
    if not await verify_secret(stored, secret, profile) or row is None:
        return None
    return row[1]


# ---------------------------------------------------------------- deletion (DELETE /me)


async def delete_account(
    db: AsyncSession,
    user_id: uuid.UUID,
    *,
    blob_targets: list[tuple[object, str]],
    hooks: list[DeletionHook],
) -> int:
    """Delete every blob under the user's prefix, run module hooks, then the user row (cascade).
    Blobs go first: if storage fails nothing is deleted from the DB and she can retry."""
    removed = 0
    for s3, bucket in blob_targets:
        removed += await delete_prefix(s3, bucket, user_prefix(user_id))  # type: ignore[arg-type]
    for hook in hooks:
        await hook(db, user_id)
    await db.execute(delete(User).where(User.id == user_id))
    return removed

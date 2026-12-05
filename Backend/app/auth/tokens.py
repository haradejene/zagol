"""Server-side secrets derivation, opaque tokens and keyed identifier hashes.

- Tokens (access, refresh) are random 256-bit values; only HMAC(secret_key, token) is stored.
- Identifiers (phone, Telegram id, account code) are stored as HMAC(pepper, kind:value).
- CSRF tokens are HMAC(secret_key, session_id): stateless double-submit.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid

from app.core.settings import Settings

_DEV_SECRET = b"zagol-dev-only-secret-key-not-for-prod"
_DEV_PEPPER = b"zagol-dev-only-pepper-not-for-prod"


def secret_key_bytes(settings: Settings) -> bytes:
    """SECRET_KEY bytes. Dev/test fall back to a fixed value; prod fails fast in Settings."""
    return settings.secret_key.get_secret_value().encode() or _DEV_SECRET


def pepper_bytes(settings: Settings) -> bytes:
    return settings.hmac_pepper.get_secret_value().encode() or _DEV_PEPPER


def new_token() -> str:
    return secrets.token_urlsafe(32)


def token_hash(key: bytes, token: str) -> bytes:
    return hmac.new(key, b"tok:" + token.encode(), hashlib.sha256).digest()


def identifier_hash(pepper: bytes, kind: str, value: str) -> bytes:
    return hmac.new(pepper, f"{kind}:{value}".encode(), hashlib.sha256).digest()


def csrf_token(key: bytes, session_id: uuid.UUID) -> str:
    return hmac.new(key, b"csrf:" + session_id.bytes, hashlib.sha256).hexdigest()


def safe_equal(a: str | bytes, b: str | bytes) -> bool:
    a_b = a.encode() if isinstance(a, str) else a
    b_b = b.encode() if isinstance(b, str) else b
    return hmac.compare_digest(a_b, b_b)

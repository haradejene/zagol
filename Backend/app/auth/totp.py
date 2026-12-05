"""RFC 6238 TOTP (SHA-1, 30 s, 6 digits) for admin accounts (FR-AUTH-3).

Admin endpoints (S13) store the secret encrypted (`org_members.totp_secret_ct`) and mark the
session `mfa_verified_at` after a successful check. Used-step replay protection is the caller's
job (remember the last accepted step per account).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
import time

STEP_S = 30
DIGITS = 6


def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def _decode(secret_b32: str) -> bytes:
    padded = secret_b32.upper() + "=" * (-len(secret_b32) % 8)
    return base64.b32decode(padded)


def hotp(key: bytes, counter: int, digits: int = DIGITS) -> str:
    mac = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = mac[-1] & 0x0F
    code = (struct.unpack(">I", mac[offset : offset + 4])[0] & 0x7FFFFFFF) % 10**digits
    return str(code).zfill(digits)


def totp(secret_b32: str, at: float | None = None, digits: int = DIGITS) -> str:
    step = int((time.time() if at is None else at) // STEP_S)
    return hotp(_decode(secret_b32), step, digits)


def verify(secret_b32: str, code: str, at: float | None = None, window: int = 1) -> int | None:
    """Return the matching time step (for replay tracking) or None. Allows +-`window` steps."""
    if not (code.isdigit() and len(code) == DIGITS):
        return None
    now_step = int((time.time() if at is None else at) // STEP_S)
    key = _decode(secret_b32)
    for step in range(now_step - window, now_step + window + 1):
        if hmac.compare_digest(hotp(key, step), code):
            return step
    return None

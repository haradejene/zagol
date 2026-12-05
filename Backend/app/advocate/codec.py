"""Base64url helpers for ciphertext and keys on the advocate API (no padding on output)."""

from __future__ import annotations

import base64
import binascii

from app.core.errors import ProblemError


def enc(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def dec(data: str, field: str, *, max_len: int, exact: int | None = None) -> bytes:
    try:
        raw = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))
    except (binascii.Error, ValueError):
        raise ProblemError(422, "invalid_base64", extra={"field": field}) from None
    if not raw or len(raw) > max_len or (exact is not None and len(raw) != exact):
        raise ProblemError(422, "invalid_length", extra={"field": field})
    return raw

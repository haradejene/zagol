"""Identifiers: UUIDv7 (RFC 9562), time-ordered for index locality. Python 3.12 has no uuid7."""

from __future__ import annotations

import secrets
import threading
import time
import uuid

_lock = threading.Lock()
_last_ms = 0
_last_rand_a = 0


def uuid7() -> uuid.UUID:
    """Return a new UUIDv7. Monotonic within a process (rand_a is a counter inside one ms)."""
    global _last_ms, _last_rand_a
    with _lock:
        ms = time.time_ns() // 1_000_000
        if ms > _last_ms:
            _last_ms = ms
            _last_rand_a = secrets.randbits(11)  # leave headroom for the in-ms counter
        else:
            ms = _last_ms
            _last_rand_a += 1
            if _last_rand_a > 0xFFF:  # counter overflow: borrow the next millisecond
                _last_ms += 1
                ms = _last_ms
                _last_rand_a = secrets.randbits(11)
        rand_a = _last_rand_a
    rand_b = secrets.randbits(62)
    value = (ms & ((1 << 48) - 1)) << 80
    value |= 0x7 << 76
    value |= rand_a << 64
    value |= 0b10 << 62
    value |= rand_b
    return uuid.UUID(int=value)


def new_id() -> uuid.UUID:
    """Default primary-key generator."""
    return uuid7()


def parse_id(value: str) -> uuid.UUID:
    """Strictly parse a canonical UUID string; raises ValueError otherwise."""
    parsed = uuid.UUID(value)
    if str(parsed) != value.lower():
        raise ValueError("non-canonical uuid")
    return parsed

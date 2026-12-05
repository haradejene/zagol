"""Phone OTP: provider interface, console provider, challenges and attempt limits.

Redis holds only HMACs: `otp:{phone_hash}` -> {code_hash, attempts}; `lock:{scope}:{hash}`.
The raw phone number exists only in the request that sends the SMS; it is never stored or logged.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from collections import deque
from dataclasses import dataclass
from typing import Protocol

from redis.asyncio import Redis

from app.core.logging import get_logger

log = get_logger(__name__)

_E164 = re.compile(r"^\+[1-9]\d{7,14}$")


def normalize_phone(raw: str) -> str:
    """Normalize to E.164. Ethiopian local forms (09.., 07.., 2519..) become +251..."""
    digits = re.sub(r"[\s\-().]", "", raw)
    if re.fullmatch(r"0[79]\d{8}", digits):
        digits = "+251" + digits[1:]
    elif re.fullmatch(r"251[79]\d{8}", digits):
        digits = "+" + digits
    elif digits.startswith("00"):
        digits = "+" + digits[2:]
    if not _E164.match(digits):
        raise ValueError("invalid phone number")
    return digits


class SmsProvider(Protocol):
    name: str

    async def send(self, to_e164: str, text: str) -> None: ...


@dataclass(frozen=True, slots=True)
class OutboxMessage:
    to: str
    text: str


class ConsoleSmsProvider:
    """Dev/test provider: keeps the last messages in memory (served by a dev-only endpoint).
    It never prints the number or the text, so dev logs stay clean too."""

    name = "console"

    def __init__(self, maxlen: int = 50) -> None:
        self.outbox: deque[OutboxMessage] = deque(maxlen=maxlen)

    async def send(self, to_e164: str, text: str) -> None:
        self.outbox.append(OutboxMessage(to_e164, text))
        log.info("sms_sent", provider=self.name, size=len(text))


class LockedError(Exception):
    def __init__(self, retry_after_s: int) -> None:
        super().__init__("locked")
        self.retry_after_s = retry_after_s


class AttemptLimiter:
    """Counts failures per (scope, subject hash); locks the subject after `max_attempts`."""

    def __init__(self, redis: Redis, *, max_attempts: int, lock_s: int) -> None:
        self._redis = redis
        self.max_attempts = max_attempts
        self.lock_s = lock_s

    def _keys(self, scope: str, subject: str) -> tuple[str, str]:
        return f"fail:{scope}:{subject}", f"lock:{scope}:{subject}"

    async def check(self, scope: str, subject: str) -> None:
        _, lock = self._keys(scope, subject)
        ttl = int(await self._redis.ttl(lock))
        if ttl > 0:
            raise LockedError(ttl)

    async def fail(self, scope: str, subject: str) -> None:
        fail, lock = self._keys(scope, subject)
        count = int(await self._redis.incr(fail))
        if count == 1:
            await self._redis.expire(fail, self.lock_s)
        if count >= self.max_attempts:
            await self._redis.set(lock, b"1", ex=self.lock_s)
            await self._redis.delete(fail)

    async def reset(self, scope: str, subject: str) -> None:
        await self._redis.delete(*self._keys(scope, subject))


class OtpService:
    def __init__(self, redis: Redis, *, key: bytes, ttl_s: int, attempts: AttemptLimiter) -> None:
        self._redis = redis
        self._key = key
        self.ttl_s = ttl_s
        self.attempts = attempts

    def _code_hash(self, subject: str, code: str) -> bytes:
        return hmac.new(self._key, f"otp:{subject}:{code}".encode(), hashlib.sha256).digest()

    async def issue(self, subject: str) -> str:
        """Create a fresh 6-digit code for the subject (phone hash hex). Returns the code."""
        await self.attempts.check("otp", subject)
        code = f"{secrets.randbelow(10**6):06d}"
        await self._redis.set(f"otp:{subject}", self._code_hash(subject, code), ex=self.ttl_s)
        return code

    async def verify(self, subject: str, code: str) -> bool:
        await self.attempts.check("otp", subject)
        stored = await self._redis.get(f"otp:{subject}")
        if stored is not None and hmac.compare_digest(stored, self._code_hash(subject, code)):
            await self._redis.delete(f"otp:{subject}")
            await self.attempts.reset("otp", subject)
            return True
        await self.attempts.fail("otp", subject)
        try:
            await self.attempts.check("otp", subject)
        except LockedError:
            await self._redis.delete(f"otp:{subject}")  # lockout also burns the challenge
            raise
        return False

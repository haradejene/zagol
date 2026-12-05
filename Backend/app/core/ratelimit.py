"""Redis sliding-window rate limiter (own Lua script, plan 000 §5).

Client key = HMAC-SHA256(HMAC_PEPPER, daily_salt || ip || ua), where daily_salt is itself
derived from the pepper and the UTC date, so it rotates at midnight UTC and is never stored.
The raw IP and user agent are never written to Redis or logs. Redis keys expire with the window.

If Redis is unavailable the limiter fails open (a survivor must never be locked out of safety
routes by an infrastructure fault) and logs the error code only.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date
from typing import Annotated, Any, Final

from fastapi import Depends, Request
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.errors import ProblemError
from app.core.logging import get_logger
from app.core.settings import Settings, get_settings
from app.core.time import utc_today

log = get_logger(__name__)

# KEYS[1]=zset key; ARGV: now_ms, window_ms, limit, member. Returns {allowed, count, oldest_ms}.
_LUA: Final = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
redis.call('ZREMRANGEBYSCORE', key, '-inf', now - window)
local count = redis.call('ZCARD', key)
local allowed = 0
if count < limit then
  redis.call('ZADD', key, now, ARGV[4])
  count = count + 1
  allowed = 1
end
redis.call('PEXPIRE', key, window)
local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
local oldest_ms = now
if oldest[2] then oldest_ms = tonumber(oldest[2]) end
return {allowed, count, oldest_ms}
"""


def daily_salt(pepper: bytes, day: date) -> bytes:
    return hmac.new(pepper, b"rl-salt:" + day.isoformat().encode(), hashlib.sha256).digest()


def client_key(pepper: bytes, ip: str, user_agent: str, day: date) -> str:
    """Pseudonymous, day-scoped client key. Irreversible without the pepper."""
    msg = daily_salt(pepper, day) + ip.encode() + b"\x00" + user_agent.encode("utf-8", "replace")
    return hmac.new(pepper, msg, hashlib.sha256).hexdigest()[:32]


@dataclass(frozen=True, slots=True)
class Decision:
    allowed: bool
    limit: int
    remaining: int
    retry_after_s: int


class RateLimiter:
    """Sliding window over a Redis sorted set (one member per accepted request)."""

    def __init__(self, redis: Redis, *, clock: Callable[[], float] = time.time) -> None:
        self._redis = redis
        self._clock = clock
        self._script = redis.register_script(_LUA)

    async def hit(self, scope: str, key: str, *, limit: int, window_s: int) -> Decision:
        now_ms = int(self._clock() * 1000)
        window_ms = window_s * 1000
        member = f"{now_ms}-{secrets.token_hex(4)}"
        res: list[Any] = await self._script(
            keys=[f"rl:{scope}:{key}"], args=[now_ms, window_ms, limit, member]
        )
        allowed, count, oldest_ms = bool(int(res[0])), int(res[1]), int(res[2])
        retry = 0 if allowed else max(1, -(-(int(oldest_ms) + window_ms - now_ms) // 1000))
        return Decision(allowed, limit, max(0, limit - count), retry)


def _pepper(settings: Settings) -> bytes:
    raw = settings.hmac_pepper.get_secret_value()
    if not raw:
        if settings.app_env == "prod":  # unreachable: prod settings fail fast without a pepper
            raise RuntimeError("HMAC_PEPPER missing")
        raw = "dev-only-pepper"
    return raw.encode()


def rate_limit(scope: str, *, limit: int, window_s: int) -> Callable[..., Awaitable[None]]:
    """FastAPI dependency factory: `Depends(rate_limit("otp", limit=5, window_s=600))`."""

    async def dependency(
        request: Request, settings: Annotated[Settings, Depends(get_settings)]
    ) -> None:
        limiter: RateLimiter = request.app.state.rate_limiter
        ip = request.client.host if request.client else "unknown"
        ua = request.headers.get("user-agent", "")
        key = client_key(_pepper(settings), ip, ua, utc_today())
        try:
            decision = await limiter.hit(scope, key, limit=limit, window_s=window_s)
        except (RedisError, OSError):
            log.error("rate_limit_unavailable", scope=scope, error_code="redis_error")
            return
        if not decision.allowed:
            raise ProblemError(
                429,
                "rate_limited",
                headers={"Retry-After": str(decision.retry_after_s)},
                extra={"retry_after": decision.retry_after_s},
            )

    return dependency

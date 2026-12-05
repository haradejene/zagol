"""S2: rate-limit client keys are pseudonymous and rotate daily; Redis outage fails open."""

from __future__ import annotations

from datetime import date

import httpx
from fastapi import Depends, FastAPI
from redis.asyncio import Redis

from app.core.ratelimit import RateLimiter, client_key, rate_limit

PEPPER = b"p" * 32


def test_key_deterministic_and_hides_ip() -> None:
    k1 = client_key(PEPPER, "196.188.12.7", "UA/1", date(2026, 12, 4))
    assert k1 == client_key(PEPPER, "196.188.12.7", "UA/1", date(2026, 12, 4))
    assert "196" not in k1
    assert len(k1) == 32


def test_key_rotates_daily_and_varies_by_ua_and_pepper() -> None:
    base = client_key(PEPPER, "1.2.3.4", "UA", date(2026, 12, 4))
    assert base != client_key(PEPPER, "1.2.3.4", "UA", date(2026, 12, 5))
    assert base != client_key(PEPPER, "1.2.3.4", "UA2", date(2026, 12, 4))
    assert base != client_key(b"q" * 32, "1.2.3.4", "UA", date(2026, 12, 4))


async def test_fails_open_when_redis_down(app: FastAPI) -> None:
    dead = Redis.from_url("redis://127.0.0.1:1/0", socket_connect_timeout=0.2)
    app.state.rate_limiter = RateLimiter(dead)

    @app.get("/t/limited", dependencies=[Depends(rate_limit("t", limit=1, window_s=60))])
    async def limited() -> dict[str, bool]:
        return {"ok": True}

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        assert (await c.get("/t/limited")).status_code == 200
        assert (await c.get("/t/limited")).status_code == 200
    await dead.aclose()

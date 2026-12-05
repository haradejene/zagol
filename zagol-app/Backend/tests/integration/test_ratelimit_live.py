"""S2: sliding-window limiter against live Redis."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator

import httpx
import pytest
from fastapi import Depends, FastAPI
from redis.asyncio import Redis

from app.core.errors import PROBLEM_JSON
from app.core.ratelimit import RateLimiter, rate_limit
from app.core.settings import get_settings

pytestmark = pytest.mark.integration


@pytest.fixture
async def redis() -> AsyncIterator[Redis]:
    r = Redis.from_url(get_settings().redis_url)
    yield r
    await r.aclose()


async def test_window_blocks_then_slides(redis: Redis) -> None:
    now = [1_000.0]
    limiter = RateLimiter(redis, clock=lambda: now[0])
    scope, key = f"test-{uuid.uuid4().hex[:8]}", "k"
    results = [await limiter.hit(scope, key, limit=3, window_s=10) for _ in range(4)]
    assert [d.allowed for d in results] == [True, True, True, False]
    assert results[2].remaining == 0
    assert results[3].retry_after_s == 10
    now[0] += 5
    assert not (await limiter.hit(scope, key, limit=3, window_s=10)).allowed
    now[0] += 5.01  # the first three hits have left the window
    assert (await limiter.hit(scope, key, limit=3, window_s=10)).allowed
    ttl = await redis.pttl(f"rl:{scope}:{key}")
    assert 0 < ttl <= 10_000


async def test_dependency_returns_429_problem_and_stores_no_ip(app: FastAPI, redis: Redis) -> None:
    app.state.rate_limiter = RateLimiter(redis)
    scope = f"dep-{uuid.uuid4().hex[:8]}"

    @app.get("/t/limited", dependencies=[Depends(rate_limit(scope, limit=2, window_s=60))])
    async def limited() -> dict[str, bool]:
        return {"ok": True}

    transport = httpx.ASGITransport(app=app, client=("198.51.100.23", 5555))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        codes = [(await c.get("/t/limited")).status_code for _ in range(2)]
        blocked = await c.get("/t/limited")
    assert codes == [200, 200]
    assert blocked.status_code == 429
    assert blocked.headers["content-type"].startswith(PROBLEM_JSON)
    assert blocked.json()["code"] == "rate_limited"
    assert int(blocked.headers["retry-after"]) >= 1
    keys = [k.decode() async for k in redis.scan_iter(f"rl:{scope}:*")]
    assert len(keys) == 1
    members = await redis.zrange(keys[0], 0, -1)
    dump = " ".join([keys[0], *(m.decode() for m in members)])
    assert "198.51.100.23" not in dump
    assert "198" not in keys[0]

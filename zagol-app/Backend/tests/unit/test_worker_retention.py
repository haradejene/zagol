"""Unit tests for Redis-backed retention cleanup."""

from __future__ import annotations

from fnmatch import fnmatch

import pytest

from app.workers.retention import sweep_expired_otps


class _RedisSnapshot:
    def __init__(self) -> None:
        self.ttls = {
            "otp:orphan": -1,
            "otp:active": 120,
            "fail:login:orphan": -1,
            "lock:login:active": 30,
        }

    async def scan(self, cursor: int, *, match: str, count: int) -> tuple[int, list[str]]:
        return 0, [key for key in self.ttls if fnmatch(key, match)]

    async def ttl(self, key: str) -> int:
        return self.ttls[key]

    async def delete(self, key: str) -> int:
        return int(self.ttls.pop(key, None) is not None)


async def test_otp_sweep_deletes_only_keys_without_ttl() -> None:
    redis = _RedisSnapshot()

    assert await sweep_expired_otps({"redis": redis}) == 2  # type: ignore[arg-type]
    assert redis.ttls == {"otp:active": 120, "lock:login:active": 30}


async def test_otp_sweep_requires_redis() -> None:
    with pytest.raises(RuntimeError, match="Redis is required"):
        await sweep_expired_otps({})

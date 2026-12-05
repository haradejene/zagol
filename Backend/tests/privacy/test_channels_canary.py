from __future__ import annotations

import hashlib
import io

import httpx
import pytest
from fastapi import FastAPI

from app.auth.deps import get_redis
from app.core.logging import configure_logging
from app.core.ratelimit import Decision
from tests.privacy.canary import Canaries, scan

pytestmark = pytest.mark.privacy


class _AllowAll:
    async def hit(self, scope: str, key: str, *, limit: int, window_s: int) -> Decision:
        return Decision(True, limit, limit, 0)


class _RedisSnapshot:
    def __init__(self) -> None:
        self.values: dict[str, str] = {}

    async def get(self, key: str) -> str | None:
        return self.values.get(key)

    async def set(self, key: str, value: str, *, ex: int) -> bool:
        self.values[key] = value
        return True

    async def delete(self, key: str) -> int:
        return int(self.values.pop(key, None) is not None)


async def test_channels_do_not_log_or_store_raw_phone_or_typed_content(app: FastAPI) -> None:
    canaries = Canaries()
    logs = io.StringIO()
    configure_logging("DEBUG", stream=logs)
    redis = _RedisSnapshot()
    app.state.rate_limiter = _AllowAll()
    app.dependency_overrides[get_redis] = lambda: redis
    phone_hash = hashlib.sha256(canaries.phone.encode()).hexdigest()

    try:
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            ussd = await client.post(
                "/api/v1/channels/ussd",
                json={
                    "sessionId": f"synthetic-{canaries.run}",
                    "phoneHash": phone_hash,
                    "text": "",
                },
            )
            sms = await client.post(
                "/api/v1/channels/sms",
                json={"phoneHash": phone_hash, "text": canaries.message},
            )
            simulator = await client.post("/api/v1/channels/ussd/simulator", json={"text": "1"})
            content = await client.get(
                "/api/v1/content/guidance",
                params={"lang": "am", "topic": "safety_guide"},
            )
        assert ussd.status_code == 200
        assert sms.status_code == 422
        assert simulator.status_code == 200
        assert simulator.json()["synthetic"] is True
        assert simulator.json()["language"] == "am"
        assert simulator.json()["needs_native_review"] is True
        assert simulator.json()["response"].startswith("CON ")
        assert any("\u1200" <= char <= "\u137f" for char in simulator.json()["response"])
        assert content.status_code == 200
        assert content.json()["audio_available"] is False

        sinks = {
            "logs": logs.getvalue(),
            "http": "\n".join(response.text for response in (ussd, sms, simulator, content)),
            "redis": repr(redis.values),
        }
        assert scan(sinks, canaries) == []
        assert phone_hash not in sinks["redis"]
        assert all(
            value in ('{"language":"en"}', '{"language":"am"}') for value in redis.values.values()
        )
    finally:
        app.dependency_overrides.pop(get_redis, None)

"""S1: /readyz against live Postgres, Redis and MinIO (compose or CI services)."""

from __future__ import annotations

import httpx
import pytest

from app.main import create_app

pytestmark = pytest.mark.integration


async def test_readyz_live_dependencies_ok() -> None:
    app = create_app()
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            r = await c.get("/readyz")
    assert r.status_code == 200, r.json()
    assert r.json()["checks"] == {"db": "ok", "redis": "ok", "storage": "ok"}

"""S1: /healthz and /readyz behaviour with dependencies up, down and hanging."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable

import httpx
import pytest
from fastapi import FastAPI

from app.core.health import get_checks
from app.core.settings import get_settings

Check = Callable[[], Awaitable[None]]


async def ok() -> None:
    return None


async def boom() -> None:
    # Planted "secret" detail: must never reach the response.
    raise ConnectionError("postgresql://zagol:hunter2@db-internal:5432")


async def hang() -> None:
    await asyncio.sleep(10)


def use_checks(app: FastAPI, checks: dict[str, Check], settings: object) -> None:
    app.dependency_overrides[get_checks] = lambda: checks
    app.dependency_overrides[get_settings] = lambda: settings


async def test_healthz_returns_200(client: httpx.AsyncClient) -> None:
    r = await client.get("/healthz")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


async def test_readyz_all_ok(app: FastAPI, client: httpx.AsyncClient, settings: object) -> None:
    use_checks(app, {"db": ok, "redis": ok, "storage": ok}, settings)
    r = await client.get("/readyz")
    assert r.status_code == 200
    assert r.json() == {"status": "ready", "checks": {"db": "ok", "redis": "ok", "storage": "ok"}}


@pytest.mark.parametrize("down", ["db", "redis", "storage"])
async def test_readyz_dependency_down_is_503(
    app: FastAPI, client: httpx.AsyncClient, settings: object, down: str
) -> None:
    checks: dict[str, Check] = {"db": ok, "redis": ok, "storage": ok}
    checks[down] = boom
    use_checks(app, checks, settings)
    r = await client.get("/readyz")
    assert r.status_code == 503
    body = r.json()
    assert body["status"] == "not_ready"
    assert body["checks"][down] == "fail"
    assert all(v == "ok" for k, v in body["checks"].items() if k != down)


async def test_readyz_timeout_is_503(
    app: FastAPI, client: httpx.AsyncClient, settings: object
) -> None:
    use_checks(app, {"db": hang, "redis": ok, "storage": ok}, settings)
    r = await asyncio.wait_for(client.get("/readyz"), timeout=5)
    assert r.status_code == 503
    assert r.json()["checks"]["db"] == "fail"


async def test_readyz_never_leaks_error_details(
    app: FastAPI, client: httpx.AsyncClient, settings: object
) -> None:
    use_checks(app, {"db": boom}, settings)
    r = await client.get("/readyz")
    text = r.text + str(r.headers)
    for leaked in ("hunter2", "db-internal", "postgresql://", "ConnectionError"):
        assert leaked not in text

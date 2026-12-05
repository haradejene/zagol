"""Shared test fixtures.

Integration tests (marker `integration`) need live Postgres, Redis and MinIO. They run when
RUN_INTEGRATION=1 (CI and `make test-int`) and are skipped otherwise.
"""

from __future__ import annotations

import io
import os
from collections.abc import AsyncIterator

import httpx
import pytest
from fastapi import FastAPI

from app.core.logging import configure_logging
from app.core.settings import Settings
from app.main import create_app


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if os.environ.get("RUN_INTEGRATION") == "1":
        return
    skip = pytest.mark.skip(reason="integration: set RUN_INTEGRATION=1 with services running")
    for item in items:
        if "integration" in item.keywords:
            item.add_marker(skip)


@pytest.fixture
def settings() -> Settings:
    return Settings(
        app_env="test",
        readiness_timeout_s=0.2,
        max_body_bytes=2048,
        cors_origins=["https://app.zagol.test"],
    )


@pytest.fixture
def app(settings: Settings) -> FastAPI:
    return create_app(settings)


@pytest.fixture
def log_stream(app: FastAPI) -> io.StringIO:
    """Captures every log line (structlog and stdlib) as rendered JSON."""
    buf = io.StringIO()
    configure_logging("DEBUG", stream=buf)
    return buf


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    """Client without lifespan: no external connections are opened."""
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c

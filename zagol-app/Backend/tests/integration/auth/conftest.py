"""API fixtures for auth tests: app on a migrated throwaway DB, live Redis and MinIO."""

from __future__ import annotations

import io
import secrets
from collections.abc import AsyncIterator
from dataclasses import dataclass

import httpx
import pytest
from fastapi import FastAPI
from pydantic import SecretStr

from app.auth.sessions import CSRF_COOKIE, CSRF_HEADER
from app.core.logging import configure_logging
from app.core.resources import Resources
from app.core.settings import Settings
from app.main import create_app
from tests.helpers.telegram import TEST_BOT_TOKEN


@dataclass
class Api:
    app: FastAPI
    settings: Settings
    logs: io.StringIO

    @property
    def resources(self) -> Resources:
        r: Resources = self.app.state.resources
        return r

    def client(self, ua: str = "Mozilla/5.0 (Linux; Android 14) synthetic") -> httpx.AsyncClient:
        transport = httpx.ASGITransport(app=self.app)
        return httpx.AsyncClient(
            transport=transport, base_url="http://test", headers={"user-agent": ua}
        )


def csrf(client: httpx.AsyncClient) -> dict[str, str]:
    return {CSRF_HEADER: client.cookies.get(CSRF_COOKIE, "")}


@pytest.fixture
async def api(db_url: str) -> AsyncIterator[Api]:
    settings = Settings(
        app_env="test",
        database_url=db_url,
        secret_key=SecretStr(secrets.token_urlsafe(32)),
        hmac_pepper=SecretStr(secrets.token_urlsafe(32)),  # fresh pepper isolates Redis keys
        telegram_bot_token=SecretStr(TEST_BOT_TOKEN),
        argon2_profile="min",
    )
    app = create_app(settings)
    logs = io.StringIO()
    configure_logging("DEBUG", stream=logs)
    async with app.router.lifespan_context(app):
        yield Api(app, settings, logs)

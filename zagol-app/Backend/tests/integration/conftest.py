"""Throwaway databases for DB tests: created on the DATABASE_URL server, dropped afterwards."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Iterator

import asyncpg
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy.engine import make_url

from app.core.settings import get_settings

ROOT_INI = "alembic.ini"


def _dsn(url: str, database: str | None = None) -> str:
    u = make_url(url).set(drivername="postgresql")
    if database:
        u = u.set(database=database)
    return u.render_as_string(hide_password=False)


async def _admin(sql: str) -> None:
    conn = await asyncpg.connect(_dsn(get_settings().database_url, "postgres"))
    try:
        await conn.execute(sql)
    finally:
        await conn.close()


def alembic_cfg(url: str) -> Config:
    cfg = Config(ROOT_INI)
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return cfg


def fresh_db_url() -> Iterator[str]:
    name = f"zagol_test_{uuid.uuid4().hex[:10]}"
    asyncio.run(_admin(f'CREATE DATABASE "{name}"'))
    url = make_url(get_settings().database_url).set(database=name)
    try:
        yield url.render_as_string(hide_password=False)
    finally:
        asyncio.run(_admin(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))


@pytest.fixture
def empty_db_url() -> Iterator[str]:
    """A brand-new empty database (for migration up/down tests)."""
    yield from fresh_db_url()


@pytest.fixture(scope="module")
def db_url() -> Iterator[str]:
    """A database migrated to head, shared by the tests of one module."""
    for url in fresh_db_url():
        command.upgrade(alembic_cfg(url), "head")
        yield url


# The app-level `api` fixture (live Postgres, Redis, MinIO) for every integration package; it was
# only visible under tests/integration/auth/, so tests/integration/vault could not find it.
from tests.integration.auth.conftest import api  # noqa: E402, F401

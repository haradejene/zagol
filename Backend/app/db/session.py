"""Async engine and session factory. Every pooled connection runs `SET ROLE <db_role>`."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

from fastapi import Request
from sqlalchemy import event
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

_SAFE_ROLE = frozenset({"zagol_app", "zagol_analytics", "zagol_maintenance"})


def create_engine(url: str, *, role: str | None) -> AsyncEngine:
    """Create the engine; with `role`, each new DBAPI connection switches to it."""
    engine = create_async_engine(url, pool_pre_ping=True)
    if role:
        if role not in _SAFE_ROLE:  # identifier is interpolated below; allowlist it
            raise ValueError("unknown db role")

        @event.listens_for(engine.sync_engine, "connect")
        def _set_role(dbapi_connection: Any, _record: Any) -> None:
            # Run on the raw asyncpg connection, outside any transaction: through the DBAPI
            # cursor it would join an implicit transaction, and the first rollback would
            # silently revert the connection to the login (owner) role.
            dbapi_connection.run_async(lambda conn: conn.execute(f"SET ROLE {role}"))

    return engine


def make_sessionmaker(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    """FastAPI dependency: one session per request, rolled back unless committed."""
    factory: async_sessionmaker[AsyncSession] = request.app.state.sessionmaker
    async with factory() as session:
        yield session

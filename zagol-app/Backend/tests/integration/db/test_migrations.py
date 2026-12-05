"""S3: migrations run up and down on an empty DB, and the schema matches the models."""

from __future__ import annotations

import asyncio

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

import app.db.models  # noqa: F401
from app.db.base import Base
from tests.integration.conftest import alembic_cfg

pytestmark = pytest.mark.integration

CORE = {
    "users",
    "auth_identities",
    "sessions",
    "consents",
    "key_bags",
    "audit_logs",
    "cases",
    "evidence_items",
    "chain_receipts",
    # S10-S12, S14
    "telegram_links",
    "telegram_group_configs",
    "protected_hashes",
    "group_blocklists",
    "takedown_logs",
    "kb_documents",
    "kb_chunks",
    "trusted_contacts",
    "takeover_items",
    "alerts",
    # S13
    "organizations",
    "org_members",
    "admin_mfa",
    "super_admins",
    "subscriptions",
    "shared_cases",
    "shared_items",
    "shared_payloads",
    "case_messages",
    "case_notes",
    "referrals",
    # S6
    "packs",
    # S19
    "partner_qr_tokens",
    "verification_records",
    "verification_vouches",
    # S15
    "insight_events",
    # S18
    "model_registry",
}


async def _state(url: str) -> tuple[set[str], bool, list[object]]:
    engine = create_async_engine(url)
    async with engine.connect() as conn:
        tables = set(
            (
                await conn.execute(
                    text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
                )
            ).scalars()
        )
        has_vector = bool(
            (await conn.execute(text("SELECT 1 FROM pg_extension WHERE extname='vector'"))).first()
        )
        diffs: list[object] = await conn.run_sync(
            lambda c: compare_metadata(MigrationContext.configure(c), Base.metadata)
        )
    await engine.dispose()
    return tables - {"alembic_version"}, has_vector, diffs


def test_upgrade_downgrade_upgrade(empty_db_url: str) -> None:
    cfg = alembic_cfg(empty_db_url)
    command.upgrade(cfg, "head")
    tables, has_vector, diffs = asyncio.run(_state(empty_db_url))
    assert tables == CORE
    assert has_vector
    assert diffs == [], diffs  # models and migrations agree

    command.downgrade(cfg, "base")
    tables, has_vector, _ = asyncio.run(_state(empty_db_url))
    assert tables == set()
    assert not has_vector

    command.upgrade(cfg, "head")  # idempotent roles/extension: a second run succeeds
    assert asyncio.run(_state(empty_db_url))[0] == CORE


def test_constraint_names_follow_convention(db_url: str) -> None:
    async def names() -> set[str]:
        engine = create_async_engine(db_url)
        async with engine.connect() as conn:
            rows = await conn.execute(
                text(
                    "SELECT conname FROM pg_constraint c JOIN pg_namespace n "
                    "ON n.oid = c.connamespace WHERE n.nspname = 'public'"
                )
            )
            result = set(rows.scalars())
        await engine.dispose()
        return result

    got = asyncio.run(names())
    assert {"pk_users", "ck_users_tier", "fk_sessions_user_id_users"} <= got

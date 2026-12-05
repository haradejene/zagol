from __future__ import annotations

import asyncio

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import create_async_engine

from app.ai.eval.registry import (
    ModelArtifactRecord,
    ModelRegistryConflictError,
    register_model_candidate,
)
from app.db.models.model_registry import ModelRegistry

pytestmark = pytest.mark.integration


def test_model_registry_is_idempotent_and_versions_are_immutable(db_url: str) -> None:
    record = ModelArtifactRecord(
        name="stage1",
        version="stage1-test",
        sha256="a" * 64,
        signature="test-signature",
    )

    async def verify() -> None:
        await register_model_candidate(db_url, record)
        await register_model_candidate(db_url, record)
        engine = create_async_engine(db_url)
        try:
            async with engine.connect() as conn:
                rows = await conn.execute(
                    select(ModelRegistry.name, ModelRegistry.version, ModelRegistry.active)
                )
                assert rows.all() == [("stage1", "stage1-test", False)]
        finally:
            await engine.dispose()
        with pytest.raises(ModelRegistryConflictError):
            await register_model_candidate(
                db_url,
                ModelArtifactRecord(
                    name=record.name,
                    version=record.version,
                    sha256="b" * 64,
                    signature=record.signature,
                ),
            )

    asyncio.run(verify())

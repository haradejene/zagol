"""Persistence for verified model artifacts in the shared model registry."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncEngine

from app.db.models.model_registry import ModelRegistry
from app.db.session import create_engine, make_sessionmaker


@dataclass(frozen=True, slots=True)
class ModelArtifactRecord:
    name: str
    version: str
    sha256: str
    signature: str


class ModelRegistryConflictError(ValueError):
    """A model version already exists with different artifact bytes or signature."""


async def register_model_candidate(database_url: str, record: ModelArtifactRecord) -> None:
    """Insert a model candidate once; a version cannot be rebound to different bytes/signature."""
    engine: AsyncEngine = create_engine(database_url, role="zagol_app")
    try:
        factory = make_sessionmaker(engine)
        async with factory() as session, session.begin():
            await session.execute(
                insert(ModelRegistry)
                .values(
                    name=record.name,
                    version=record.version,
                    sha256=record.sha256,
                    signature=record.signature,
                    active=False,
                )
                .on_conflict_do_nothing(constraint="uq_model_registry_name_version")
            )
            existing = await session.scalar(
                select(ModelRegistry).where(
                    ModelRegistry.name == record.name,
                    ModelRegistry.version == record.version,
                )
            )
            if existing is None:
                raise RuntimeError("model registry candidate could not be verified after insert")
            if existing.sha256 != record.sha256 or existing.signature != record.signature:
                raise ModelRegistryConflictError(
                    "model registry version already maps to another artifact"
                )
    finally:
        await engine.dispose()

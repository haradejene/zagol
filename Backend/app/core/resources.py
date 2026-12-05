"""Process-scoped external resources (DB engine, Redis, S3) created and closed in the app lifespan.

They live on `app.state.resources`, not in module globals, and handlers get them through
FastAPI dependencies.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, cast

import boto3
from botocore.config import Config as BotoConfig
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.settings import Settings
from app.db.session import create_engine

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client


@dataclass(frozen=True, slots=True)
class Resources:
    """Handles to the infrastructure the API depends on."""

    engine: AsyncEngine
    redis: Redis
    s3: S3Client
    bucket: str

    async def aclose(self) -> None:
        await self.redis.aclose()
        await self.engine.dispose()
        self.s3.close()


def make_s3_client(settings: Settings) -> S3Client:
    """Build an S3 client for MinIO/S3 with short timeouts and path-style addressing.

    With `STORAGE_BACKEND=postgres` this returns the database-backed store instead, which answers
    the same calls (see `app.core.db_storage`)."""
    if settings.storage_backend == "postgres":
        from app.core.db_storage import PostgresObjectStore

        store = PostgresObjectStore(settings.database_url, role=settings.db_role or None)
        return cast("S3Client", store)
    client: S3Client = boto3.client(
        "s3",
        endpoint_url=settings.s3_endpoint,
        region_name=settings.s3_region,
        aws_access_key_id=settings.s3_access_key.get_secret_value() or None,
        aws_secret_access_key=settings.s3_secret_key.get_secret_value() or None,
        config=BotoConfig(
            connect_timeout=2,
            read_timeout=5,
            retries={"max_attempts": 1},
            s3={"addressing_style": "path"},
        ),
    )
    return client


def create_resources(settings: Settings) -> Resources:
    """Create (lazily connecting) clients; nothing touches the network until first use."""
    return Resources(
        engine=create_engine(settings.database_url, role=settings.db_role or None),
        redis=Redis.from_url(settings.redis_url, socket_connect_timeout=2, socket_timeout=2),
        s3=make_s3_client(settings),
        bucket=settings.s3_bucket,
    )

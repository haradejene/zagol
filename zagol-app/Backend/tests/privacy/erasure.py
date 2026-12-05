"""Privacy helpers: dump every sink as text, and prove a user is fully erased."""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

import anyio
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.storage import user_prefix

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client


async def dump_db_text(engine: AsyncEngine) -> str:
    """Every row of every public table as text (bytea included, escaped), like a pg_dump."""
    out: list[str] = []
    async with engine.connect() as conn:
        tables = (
            await conn.execute(text("SELECT tablename FROM pg_tables WHERE schemaname='public'"))
        ).scalars()
        for t in list(tables):
            rows = await conn.execute(text(f'SELECT t::text FROM "{t}" t'))  # noqa: S608
            out.extend(f"{t}: {r}" for r in rows.scalars())
    return "\n".join(out)


async def dump_redis(redis: Redis, *, pattern: str = "*") -> str:
    out: list[str] = []
    async for key in redis.scan_iter(match=pattern, count=500):
        kind = await redis.type(key)
        if isinstance(kind, bytes):
            kind = kind.decode()
        if kind == "string":
            value: object = await redis.get(key)
        elif kind == "hash":
            value = await redis.hgetall(key)
        elif kind == "list":
            value = await redis.lrange(key, 0, -1)
        elif kind == "set":
            value = await redis.smembers(key)
        elif kind == "zset":
            value = await redis.zrange(key, 0, -1, withscores=True)
        elif kind == "stream":
            value = await redis.xrange(key, min="-", max="+")
        else:
            value = kind
        out.append(f"{key!r} {value!r}")
    return "\n".join(out)


async def dump_object_storage(s3: S3Client, buckets: list[str]) -> str:
    """Dump every object key, metadata field, and body from the test buckets."""

    def _dump() -> str:
        out: list[str] = []
        for bucket in buckets:
            request: dict[str, str] = {}
            while True:
                page = s3.list_objects_v2(Bucket=bucket, **request)
                for item in page.get("Contents", []):
                    key = item["Key"]
                    head = s3.head_object(Bucket=bucket, Key=key)
                    response = s3.get_object(Bucket=bucket, Key=key)
                    body = response["Body"]
                    try:
                        content = body.read()
                    finally:
                        body.close()
                    out.append(f"{bucket}:{key}:{head.get('Metadata', {})!r}:{content!r}")
                if not page.get("IsTruncated"):
                    break
                request = {"ContinuationToken": page["NextContinuationToken"]}
        return "\n".join(out)

    return await anyio.to_thread.run_sync(_dump)


async def dump_job_payloads(redis: Redis) -> str:
    """Inspect queued and persisted arq payloads, not just their Redis key names."""
    return await dump_redis(redis, pattern="arq:*")


async def user_row_counts(engine: AsyncEngine, user_id: uuid.UUID) -> dict[str, int]:
    """Rows mentioning the user id in any uuid column of any table except audit_logs (C3)."""
    counts: dict[str, int] = {}
    async with engine.connect() as conn:
        cols = await conn.execute(
            text(
                "SELECT table_name, column_name FROM information_schema.columns "
                "WHERE table_schema='public' AND data_type='uuid' AND table_name <> 'audit_logs'"
            )
        )
        for table, column in cols.all():
            n = (
                await conn.execute(
                    text(f'SELECT count(*) FROM "{table}" WHERE "{column}" = :u'),  # noqa: S608
                    {"u": user_id},
                )
            ).scalar_one()
            if n:
                counts[f"{table}.{column}"] = int(n)
    return counts


async def user_object_keys(s3: S3Client, buckets: list[str], user_id: uuid.UUID) -> list[str]:
    def _list() -> list[str]:
        keys: list[str] = []
        for b in buckets:
            resp = s3.list_objects_v2(Bucket=b, Prefix=user_prefix(user_id))
            keys.extend(o["Key"] for o in resp.get("Contents", []))
        return keys

    return await anyio.to_thread.run_sync(_list)


async def assert_user_erased(
    engine: AsyncEngine, s3: S3Client, buckets: list[str], user_id: uuid.UUID
) -> None:
    rows = await user_row_counts(engine, user_id)
    assert rows == {}, f"rows left for user: {rows}"
    keys = await user_object_keys(s3, buckets, user_id)
    assert keys == [], f"blobs left for user: {len(keys)}"

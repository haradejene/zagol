"""Object storage kept in PostgreSQL (`STORAGE_BACKEND=postgres`), for small deployments that have a
database but no S3-compatible bucket.

`PostgresObjectStore` implements the subset of the boto3 S3 client that Zagol calls (put, get,
delete, batch delete, list by prefix, head bucket, close) with the same request and response
shapes, so callers do not change. "Buckets" are a column, so the evidence and ID-image namespaces
stay apart.
What is stored is unchanged: vault items are ciphertext sealed on the phone, and ID images are
encrypted with the isolated ID key before they reach storage.

Callers run these methods in worker threads (`anyio.to_thread`), so this uses a synchronous
psycopg engine with its own small pool. Like the async engine, every pooled connection switches to
the least-privilege application role.
"""

from __future__ import annotations

import io
from collections.abc import Iterator, Mapping, Sequence
from typing import Any

from botocore.exceptions import ClientError
from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.engine import make_url

_SAFE_ROLE = frozenset({"zagol_app", "zagol_maintenance"})
_PAGE_SIZE = 1000
_SSL_MODES = frozenset({"disable", "allow", "prefer", "require", "verify-ca", "verify-full"})
# asyncpg-only query options that psycopg/libpq would reject.
_ASYNCPG_ONLY = frozenset(
    {"prepared_statement_cache_size", "statement_cache_size", "prepared_statement_name_func"}
)


def sync_database_url(url: str) -> str:
    """Turn the app's `postgresql+asyncpg://` URL into a psycopg one (`ssl=` -> `sslmode=`)."""
    u = make_url(url)
    query: dict[str, Any] = {k: v for k, v in u.query.items() if k not in _ASYNCPG_ONLY}
    ssl = query.pop("ssl", None)
    if isinstance(ssl, tuple):
        ssl = ssl[0] if ssl else None
    if ssl is not None and "sslmode" not in query:
        value = str(ssl).lower()
        query["sslmode"] = (
            value if value in _SSL_MODES else ("require" if value == "true" else "disable")
        )
    return u.set(drivername="postgresql+psycopg", query=query).render_as_string(hide_password=False)


def _client_error(code: str, status: int, operation: str) -> ClientError:
    response: Any = {
        "Error": {"Code": code, "Message": code},
        "ResponseMetadata": {"HTTPStatusCode": status},
    }
    return ClientError(response, operation)


def _as_bytes(body: object) -> bytes:
    if isinstance(body, bytes | bytearray | memoryview):
        return bytes(body)
    read = getattr(body, "read", None)
    if callable(read):
        data = read()
        if isinstance(data, bytes | bytearray | memoryview):
            return bytes(data)
    raise TypeError("Body must be bytes or a binary file object")


class _ListObjectsV2Paginator:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def paginate(self, *, Bucket: str, Prefix: str = "", **_: object) -> Iterator[dict[str, Any]]:  # noqa: N803
        after = ""
        while True:
            with self._engine.connect() as conn:
                rows = conn.execute(
                    text(
                        "SELECT key, size_bytes, last_modified FROM object_store "
                        "WHERE bucket = :bucket AND left(key, length(:prefix)) = :prefix "
                        "AND key > :after ORDER BY key LIMIT :limit"
                    ),
                    {"bucket": Bucket, "prefix": Prefix, "after": after, "limit": _PAGE_SIZE},
                ).all()
            contents = [
                {"Key": r.key, "Size": r.size_bytes, "LastModified": r.last_modified} for r in rows
            ]
            yield {"Contents": contents, "KeyCount": len(contents)} if contents else {"KeyCount": 0}
            if len(rows) < _PAGE_SIZE:
                return
            after = rows[-1].key


class PostgresObjectStore:
    """Drop-in for the boto3 S3 client methods Zagol uses, backed by the `object_store` table."""

    def __init__(self, database_url: str, *, role: str | None) -> None:
        self._engine = create_engine(
            sync_database_url(database_url),
            pool_pre_ping=True,
            pool_size=2,
            max_overflow=2,
            connect_args={"connect_timeout": 5},
        )
        if role:
            if role not in _SAFE_ROLE:  # interpolated below; allowlist it
                raise ValueError("unknown db role")

            @event.listens_for(self._engine, "connect")
            def _set_role(dbapi_connection: Any, _record: Any) -> None:
                # Outside a transaction, so a later rollback cannot revert the role.
                dbapi_connection.autocommit = True
                with dbapi_connection.cursor() as cur:
                    cur.execute(f"SET ROLE {role}")
                dbapi_connection.autocommit = False

    def put_object(
        self,
        *,
        Bucket: str,  # noqa: N803
        Key: str,  # noqa: N803
        Body: object,  # noqa: N803
        ContentType: str | None = None,  # noqa: N803
        **_: object,
    ) -> dict[str, Any]:
        data = _as_bytes(Body)
        with self._engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO object_store (bucket, key, body, content_type, size_bytes) "
                    "VALUES (:bucket, :key, :body, :ct, :size) "
                    "ON CONFLICT (bucket, key) DO UPDATE SET body = EXCLUDED.body, "
                    "content_type = EXCLUDED.content_type, size_bytes = EXCLUDED.size_bytes, "
                    "last_modified = now()"
                ),
                {"bucket": Bucket, "key": Key, "body": data, "ct": ContentType, "size": len(data)},
            )
        return {}

    def get_object(self, *, Bucket: str, Key: str, **_: object) -> dict[str, Any]:  # noqa: N803
        with self._engine.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT body, content_type, last_modified FROM object_store "
                    "WHERE bucket = :bucket AND key = :key"
                ),
                {"bucket": Bucket, "key": Key},
            ).first()
        if row is None:
            raise _client_error("NoSuchKey", 404, "GetObject")
        body = bytes(row.body)
        return {
            "Body": io.BytesIO(body),
            "ContentLength": len(body),
            "ContentType": row.content_type or "application/octet-stream",
            "LastModified": row.last_modified,
        }

    def delete_object(self, *, Bucket: str, Key: str, **_: object) -> dict[str, Any]:  # noqa: N803
        with self._engine.begin() as conn:
            conn.execute(
                text("DELETE FROM object_store WHERE bucket = :bucket AND key = :key"),
                {"bucket": Bucket, "key": Key},
            )
        return {}

    def delete_objects(
        self,
        *,
        Bucket: str,  # noqa: N803
        Delete: Mapping[str, Any],  # noqa: N803
        **_: object,
    ) -> dict[str, Any]:
        objects: Sequence[Mapping[str, Any]] = Delete.get("Objects", [])
        keys = [str(o["Key"]) for o in objects if o.get("Key")]
        if keys:
            with self._engine.begin() as conn:
                conn.execute(
                    text("DELETE FROM object_store WHERE bucket = :bucket AND key = ANY(:keys)"),
                    {"bucket": Bucket, "keys": keys},
                )
        return {} if Delete.get("Quiet") else {"Deleted": [{"Key": k} for k in keys]}

    def get_paginator(self, operation_name: str) -> _ListObjectsV2Paginator:
        if operation_name != "list_objects_v2":
            raise NotImplementedError(operation_name)
        return _ListObjectsV2Paginator(self._engine)

    def head_bucket(self, *, Bucket: str, **_: object) -> dict[str, Any]:  # noqa: N803
        """Readiness: the table is reachable with the app's privileges (buckets are implicit)."""
        del Bucket
        with self._engine.connect() as conn:
            conn.execute(text("SELECT 1 FROM object_store LIMIT 1"))
        return {}

    def close(self) -> None:
        self._engine.dispose()

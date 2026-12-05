"""STORAGE_BACKEND=postgres: the database object store answers the S3 calls Zagol makes."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from botocore.exceptions import ClientError

from app.core.db_storage import PostgresObjectStore, sync_database_url
from app.core.storage import _delete_prefix_sync
from app.vault.service import _get_object_sync, _put_object_sync
from app.verification.storage import _get_sync, _purge_before_sync, _put_sync

BUCKET = "zagol-evidence"
ID_BUCKET = "zagol-id-images"


@pytest.fixture(scope="module")
def store(db_url: str) -> Iterator[PostgresObjectStore]:
    s = PostgresObjectStore(db_url, role="zagol_app")  # least-privilege role, as in the app
    yield s
    s.close()


def test_put_get_overwrite_and_delete(store: PostgresObjectStore) -> None:
    key = f"u/{uuid.uuid4()}/cases/{uuid.uuid4()}/item.bin"
    _put_object_sync(store, BUCKET, key, b"\x00ciphertext\xff")  # type: ignore[arg-type]
    assert _get_object_sync(store, BUCKET, key) == b"\x00ciphertext\xff"  # type: ignore[arg-type]
    _put_object_sync(store, BUCKET, key, b"v2")  # type: ignore[arg-type]
    assert _get_object_sync(store, BUCKET, key) == b"v2"  # type: ignore[arg-type]
    store.delete_object(Bucket=BUCKET, Key=key)
    with pytest.raises(ClientError) as err:
        store.get_object(Bucket=BUCKET, Key=key)
    assert err.value.response["Error"]["Code"] == "NoSuchKey"


def test_buckets_are_separate_namespaces(store: PostgresObjectStore) -> None:
    key = f"u/{uuid.uuid4()}/same-key.bin"
    store.put_object(Bucket=BUCKET, Key=key, Body=b"evidence")
    assert _get_sync(store, ID_BUCKET, key) is None  # type: ignore[arg-type]
    assert _get_object_sync(store, BUCKET, key) == b"evidence"  # type: ignore[arg-type]


def test_delete_prefix_removes_only_that_user(store: PostgresObjectStore) -> None:
    mine, other = uuid.uuid4(), uuid.uuid4()
    for i in range(3):
        store.put_object(Bucket=BUCKET, Key=f"u/{mine}/cases/c/{i}.bin", Body=b"x")
    store.put_object(Bucket=BUCKET, Key=f"u/{other}/cases/c/0.bin", Body=b"y")
    # Prefix characters that are LIKE wildcards must be matched literally.
    store.put_object(Bucket=BUCKET, Key=f"u/{mine}_x/0.bin", Body=b"z")
    assert _delete_prefix_sync(store, BUCKET, f"u/{mine}/") == 3  # type: ignore[arg-type]
    assert _get_object_sync(store, BUCKET, f"u/{other}/cases/c/0.bin") == b"y"  # type: ignore[arg-type]
    assert _get_object_sync(store, BUCKET, f"u/{mine}_x/0.bin") == b"z"  # type: ignore[arg-type]


def test_purge_before_sweeps_old_id_images(store: PostgresObjectStore) -> None:
    key = f"u/{uuid.uuid4()}/verification/{uuid.uuid4()}/id.png"
    _put_sync(store, ID_BUCKET, key, b"sealed-image")  # type: ignore[arg-type]
    assert _purge_before_sync(store, ID_BUCKET, datetime.now(UTC) - timedelta(hours=1)) == 0  # type: ignore[arg-type]
    assert _purge_before_sync(store, ID_BUCKET, datetime.now(UTC) + timedelta(seconds=5)) >= 1  # type: ignore[arg-type]
    assert _get_sync(store, ID_BUCKET, key) is None  # type: ignore[arg-type]


def test_head_bucket_is_the_readiness_probe(store: PostgresObjectStore) -> None:
    assert store.head_bucket(Bucket=BUCKET) == {}


def test_sync_url_maps_asyncpg_ssl_to_libpq_sslmode() -> None:
    url = sync_database_url("postgresql+asyncpg://u:p@db.example/zagol?ssl=require")
    assert url == "postgresql+psycopg://u:p@db.example/zagol?sslmode=require"
    assert sync_database_url("postgresql+asyncpg://u:p@h/d").startswith("postgresql+psycopg://")

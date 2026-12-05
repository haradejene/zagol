"""Object-storage helpers. Convention: every user-owned object lives under `u/{user_id}/`, so
account deletion can remove all of them by prefix."""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

import anyio

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client
    from mypy_boto3_s3.type_defs import ObjectIdentifierTypeDef


def user_prefix(user_id: uuid.UUID) -> str:
    return f"u/{user_id}/"


def _delete_prefix_sync(s3: S3Client, bucket: str, prefix: str) -> int:
    deleted = 0
    paginator = s3.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
        keys: list[ObjectIdentifierTypeDef] = [{"Key": o["Key"]} for o in page.get("Contents", [])]
        if keys:
            s3.delete_objects(Bucket=bucket, Delete={"Objects": keys, "Quiet": True})
            deleted += len(keys)
    return deleted


async def delete_prefix(s3: S3Client, bucket: str, prefix: str) -> int:
    """Delete every object under `prefix`; returns how many were removed."""
    return await anyio.to_thread.run_sync(_delete_prefix_sync, s3, bucket, prefix)

"""Isolated ID-image bucket storage and ephemeral signed view URLs (NFR-SEC-3, FR-ADM-2).

ID and selfie images:
- Live ONLY in `settings.s3_id_bucket` (never in `settings.s3_bucket` or the database).
- Are encrypted at rest with a dedicated SecretBox key (`id_image_encryption_key`, or
  domain-separated derivation from `secret_key`), independent from vault/evidence keys.
- Are stored under `u/{user_id}/verification/{record_id}/{kind}.png` so `DELETE /me` prefix
  deletion also clears any pending images.
- Are served to admins ONLY through ephemeral HMAC-signed URLs bound to `(record_id, kind,
  viewer_id, expires_at)` with `Content-Disposition: inline` and `Cache-Control: no-store`.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import uuid
from collections.abc import Sequence
from datetime import datetime
from typing import TYPE_CHECKING, Literal

import anyio
import nacl.secret
import nacl.utils
from botocore.exceptions import ClientError

from app.core.errors import ProblemError
from app.core.settings import Settings

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client
    from mypy_boto3_s3.type_defs import ObjectIdentifierTypeDef

ImageKind = Literal["id", "selfie"]


def id_bucket_box(settings: Settings, *, fallback_secret: bytes) -> nacl.secret.SecretBox:
    """Dedicated symmetric key for the isolated ID-image bucket (NFR-SEC-3)."""
    raw = settings.id_image_encryption_key.get_secret_value().strip()
    seed = raw.encode("utf-8") if raw else fallback_secret
    key = hashlib.sha256(b"zagol-isolated-id-bucket-v1:" + seed).digest()
    return nacl.secret.SecretBox(key)


def image_object_key(user_id: uuid.UUID, record_id: uuid.UUID, kind: ImageKind) -> str:
    return f"u/{user_id}/verification/{record_id}/{kind}.png"


def _put_sync(s3: S3Client, bucket: str, key: str, body: bytes) -> None:
    s3.put_object(
        Bucket=bucket,
        Key=key,
        Body=body,
        ContentType="application/octet-stream",
        Metadata={"purpose": "tier2-verification-ephemeral"},
    )


def _get_sync(s3: S3Client, bucket: str, key: str) -> bytes | None:
    try:
        resp = s3.get_object(Bucket=bucket, Key=key)
    except ClientError as exc:
        code = str(exc.response.get("Error", {}).get("Code", ""))
        if code in ("NoSuchKey", "404", "NotFound"):
            return None
        raise
    body = resp["Body"].read()
    return bytes(body)


def _delete_keys_sync(s3: S3Client, bucket: str, keys: Sequence[str]) -> int:
    clean: list[ObjectIdentifierTypeDef] = [{"Key": k} for k in keys if k]
    if not clean:
        return 0
    s3.delete_objects(Bucket=bucket, Delete={"Objects": clean, "Quiet": True})
    return len(clean)


def _purge_before_sync(s3: S3Client, bucket: str, cutoff: datetime) -> int:
    """Safety sweep: remove any object in the isolated ID bucket whose LastModified <= cutoff."""
    deleted = 0
    paginator = s3.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=bucket):
        expired: list[ObjectIdentifierTypeDef] = [
            {"Key": obj["Key"]}
            for obj in page.get("Contents", [])
            if obj.get("LastModified") is not None and obj["LastModified"] <= cutoff
        ]
        if expired:
            s3.delete_objects(Bucket=bucket, Delete={"Objects": expired, "Quiet": True})
            deleted += len(expired)
    return deleted


async def store_verification_images(
    s3: S3Client,
    *,
    id_bucket: str,
    box: nacl.secret.SecretBox,
    user_id: uuid.UUID,
    record_id: uuid.UUID,
    id_png: bytes,
    selfie_png: bytes,
) -> tuple[str, str]:
    id_key = image_object_key(user_id, record_id, "id")
    selfie_key = image_object_key(user_id, record_id, "selfie")
    id_ct = bytes(box.encrypt(id_png, nacl.utils.random(24)))
    selfie_ct = bytes(box.encrypt(selfie_png, nacl.utils.random(24)))
    await anyio.to_thread.run_sync(_put_sync, s3, id_bucket, id_key, id_ct)
    try:
        await anyio.to_thread.run_sync(_put_sync, s3, id_bucket, selfie_key, selfie_ct)
    except Exception:
        await delete_verification_images(s3, id_bucket=id_bucket, keys=[id_key])
        raise
    return id_key, selfie_key


async def load_verification_image(
    s3: S3Client,
    *,
    id_bucket: str,
    box: nacl.secret.SecretBox,
    key: str,
) -> bytes:
    ct = await anyio.to_thread.run_sync(_get_sync, s3, id_bucket, key)
    if ct is None:
        raise ProblemError(404, "image_not_found", detail="Verification image is no longer stored.")
    return bytes(box.decrypt(ct))


async def delete_verification_images(
    s3: S3Client,
    *,
    id_bucket: str,
    keys: Sequence[str | None],
) -> int:
    present = [k for k in keys if k]
    if not present:
        return 0
    return await anyio.to_thread.run_sync(_delete_keys_sync, s3, id_bucket, present)


async def purge_expired_bucket_objects(
    s3: S3Client,
    *,
    id_bucket: str,
    cutoff: datetime,
) -> int:
    return await anyio.to_thread.run_sync(_purge_before_sync, s3, id_bucket, cutoff)


# ---------------------------------------------------------------- ephemeral signed view URLs


def _url_signing_key(secret_key: bytes) -> bytes:
    return hashlib.sha256(b"zagol-verify-image-url-v1:" + secret_key).digest()


def _url_sig(
    *,
    verification_id: uuid.UUID,
    kind: ImageKind,
    viewer_id: uuid.UUID,
    exp_ts: int,
    secret_key: bytes,
) -> str:
    msg = f"{verification_id}:{kind}:{viewer_id}:{exp_ts}".encode("ascii")
    mac = hmac.new(_url_signing_key(secret_key), msg, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(mac).decode("ascii").rstrip("=")


def sign_image_url(
    *,
    verification_id: uuid.UUID,
    kind: ImageKind,
    viewer_id: uuid.UUID,
    expires_at: datetime,
    secret_key: bytes,
) -> str:
    exp_ts = int(expires_at.timestamp())
    sig = _url_sig(
        verification_id=verification_id,
        kind=kind,
        viewer_id=viewer_id,
        exp_ts=exp_ts,
        secret_key=secret_key,
    )
    return f"/api/v1/admin/verification/{verification_id}/images/{kind}?exp={exp_ts}&sig={sig}"


def verify_image_signature(
    *,
    verification_id: uuid.UUID,
    kind: ImageKind,
    viewer_id: uuid.UUID,
    exp_ts: int,
    sig: str,
    secret_key: bytes,
    now: datetime,
) -> bool:
    if exp_ts <= int(now.timestamp()):
        return False
    expected = _url_sig(
        verification_id=verification_id,
        kind=kind,
        viewer_id=viewer_id,
        exp_ts=exp_ts,
        secret_key=secret_key,
    )
    return hmac.compare_digest(expected, sig)

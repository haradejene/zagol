"""Vault service: cases, encrypted item upload, hash chaining, Ed25519 receipts, and S3 blobs.

Zero plaintext is stored or logged anywhere. All user-owned S3 objects live under
`u/{user_id}/cases/{case_id}/{item_id}.bin`, so `DELETE /me` and case deletion remove them cleanly.
"""

from __future__ import annotations

import contextlib
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING

import anyio
from botocore.exceptions import BotoCoreError, ClientError
from nacl.signing import SigningKey
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import record as audit
from app.core.errors import ProblemError
from app.core.ids import new_id
from app.core.logging import get_logger
from app.core.storage import delete_prefix, user_prefix
from app.core.time import utcnow
from app.db.models.vault import Case, ChainReceipt, EvidenceItem
from app.vault.chain import (
    ChainEntry,
    ChainVerifyResult,
    compute_chain_hash,
    genesis_hash,
    verify_chain,
)
from app.vault.crypto import key_id_for
from app.vault.receipts import issue_receipt
from app.vault.schemas import ItemMetadataIn

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client

log = get_logger(__name__)


def case_prefix(user_id: uuid.UUID, case_id: uuid.UUID) -> str:
    """Object-storage key prefix for all ciphertext blobs in one case."""
    return f"{user_prefix(user_id)}cases/{case_id}/"


def item_object_key(user_id: uuid.UUID, case_id: uuid.UUID, item_id: uuid.UUID) -> str:
    """Object-storage key for a single encrypted evidence item blob."""
    return f"{case_prefix(user_id, case_id)}{item_id}.bin"


def _put_object_sync(s3: S3Client, bucket: str, key: str, data: bytes) -> None:
    s3.put_object(
        Bucket=bucket,
        Key=key,
        Body=data,
        ContentType="application/octet-stream",
    )


def _get_object_sync(s3: S3Client, bucket: str, key: str) -> bytes:
    resp = s3.get_object(Bucket=bucket, Key=key)
    body = resp["Body"].read()
    return bytes(body)


def _delete_object_sync(s3: S3Client, bucket: str, key: str) -> None:
    s3.delete_object(Bucket=bucket, Key=key)


async def _get_owned_case(
    db: AsyncSession,
    user_id: uuid.UUID,
    case_id: uuid.UUID,
    *,
    for_update: bool = False,
) -> Case:
    stmt = select(Case).where(Case.id == case_id, Case.user_id == user_id)
    if for_update:
        stmt = stmt.with_for_update()
    case = (await db.execute(stmt)).scalar_one_or_none()
    if case is None:
        raise ProblemError(404, "case_not_found")
    return case


async def _get_owned_item(
    db: AsyncSession,
    user_id: uuid.UUID,
    item_id: uuid.UUID,
) -> EvidenceItem:
    stmt = select(EvidenceItem).where(EvidenceItem.id == item_id, EvidenceItem.user_id == user_id)
    item = (await db.execute(stmt)).scalar_one_or_none()
    if item is None:
        raise ProblemError(404, "item_not_found")
    return item


async def create_case(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    title_ct: bytes,
    insight_opt_in: bool = False,
) -> tuple[Case, int]:
    if insight_opt_in:
        raise ProblemError(422, "insights_contribution_required")
    cid = new_id()
    genesis = genesis_hash(cid)
    case = Case(
        id=cid,
        user_id=user_id,
        title_ct=title_ct,
        status="open",
        share_mode="none",
        insight_opt_in=insight_opt_in,
        genesis_hash=genesis,
        last_chain_hash=genesis,
        next_seq=1,
    )
    db.add(case)
    await db.flush()
    await audit(
        db,
        actor_kind="user",
        actor_id=user_id,
        action="vault.case.create",
        target_kind="case",
        target_id=cid,
    )
    return case, 0


async def list_cases(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    limit: int = 50,
) -> list[tuple[Case, int]]:
    count_subq = (
        select(EvidenceItem.case_id, func.count(EvidenceItem.id).label("cnt"))
        .where(EvidenceItem.user_id == user_id)
        .group_by(EvidenceItem.case_id)
        .subquery()
    )
    stmt = (
        select(Case, func.coalesce(count_subq.c.cnt, 0))
        .outerjoin(count_subq, Case.id == count_subq.c.case_id)
        .where(Case.user_id == user_id)
        .order_by(Case.created_at.desc(), Case.id.desc())
        .limit(limit)
    )
    rows = (await db.execute(stmt)).all()
    return [(row[0], int(row[1])) for row in rows]


async def get_case(db: AsyncSession, *, user_id: uuid.UUID, case_id: uuid.UUID) -> tuple[Case, int]:
    case = await _get_owned_case(db, user_id, case_id)
    cnt = int(
        (
            await db.execute(
                select(func.count(EvidenceItem.id)).where(EvidenceItem.case_id == case.id)
            )
        ).scalar_one()
    )
    return case, cnt


async def patch_case(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    case_id: uuid.UUID,
    title_ct: bytes | None = None,
    status: str | None = None,
    insight_opt_in: bool | None = None,
) -> tuple[Case, int]:
    case = await _get_owned_case(db, user_id, case_id, for_update=True)
    if title_ct is not None:
        case.title_ct = title_ct
    if status is not None:
        case.status = status
    if insight_opt_in is not None:
        if insight_opt_in and not case.insight_opt_in:
            raise ProblemError(422, "insights_contribution_required")
        case.insight_opt_in = insight_opt_in
    await db.flush()
    await db.refresh(case)
    await audit(
        db,
        actor_kind="user",
        actor_id=user_id,
        action="vault.case.update",
        target_kind="case",
        target_id=case.id,
    )
    return await get_case(db, user_id=user_id, case_id=case.id)


async def get_case_notes(
    db: AsyncSession, *, user_id: uuid.UUID, case_id: uuid.UUID
) -> tuple[bytes | None, datetime | None]:
    case = await _get_owned_case(db, user_id, case_id)
    return case.notes_ct, case.notes_updated_at


async def put_case_notes(
    db: AsyncSession, *, user_id: uuid.UUID, case_id: uuid.UUID, notes_ct: bytes | None
) -> tuple[bytes | None, datetime | None]:
    """Replace (or clear) her encrypted notes. Notes never touch items or the hash chain."""
    case = await _get_owned_case(db, user_id, case_id, for_update=True)
    case.notes_ct = notes_ct
    case.notes_updated_at = utcnow() if notes_ct is not None else None
    await db.flush()
    await audit(
        db,
        actor_kind="user",
        actor_id=user_id,
        action="vault.case.notes",
        target_kind="case",
        target_id=case.id,
    )
    return case.notes_ct, case.notes_updated_at


async def delete_case(
    db: AsyncSession,
    s3: S3Client,
    bucket: str,
    *,
    user_id: uuid.UUID,
    case_id: uuid.UUID,
) -> int:
    case = await _get_owned_case(db, user_id, case_id, for_update=True)
    try:
        removed = await delete_prefix(s3, bucket, case_prefix(user_id, case.id))
    except (BotoCoreError, ClientError, OSError) as exc:
        log.error("vault_case_blob_delete_failed", exc_type=type(exc).__name__)
        raise ProblemError(
            503,
            "storage_unavailable",
            detail="Could not delete encrypted blobs. Try again.",
        ) from None
    await db.execute(delete(Case).where(Case.id == case.id, Case.user_id == user_id))
    await audit(
        db,
        actor_kind="user",
        actor_id=user_id,
        action="vault.case.delete",
        target_kind="case",
        target_id=case.id,
        meta={"blobs": removed},
    )
    return removed


async def append_item(
    db: AsyncSession,
    s3: S3Client,
    bucket: str,
    signing_key: SigningKey,
    *,
    user_id: uuid.UUID,
    case_id: uuid.UUID,
    meta: ItemMetadataIn,
    ciphertext: bytes,
    max_bytes: int,
) -> tuple[EvidenceItem, ChainReceipt]:
    if not ciphertext:
        raise ProblemError(422, "empty_ciphertext", detail="Encrypted payload cannot be empty.")
    if len(ciphertext) > max_bytes:
        raise ProblemError(413, "payload_too_large", detail="Item exceeds maximum allowed size.")

    case = await _get_owned_case(db, user_id, case_id, for_update=True)
    if meta.expected_seq is not None and meta.expected_seq != case.next_seq - 1:
        raise ProblemError(
            409,
            "seq_conflict",
            detail="Case sequence has advanced; refresh chain and retry.",
            extra={"current_seq": case.next_seq - 1},
        )
    if await db.get(EvidenceItem, meta.item_id) is not None:
        raise ProblemError(409, "duplicate_item", detail="Item id already exists.")

    seq = case.next_seq
    prev_hash = case.last_chain_hash
    chain_hash = compute_chain_hash(prev_hash, meta.item_hash, meta.captured_at)
    received_at = utcnow()
    receipt_data = issue_receipt(
        signing_key,
        case_id=case.id,
        seq=seq,
        chain_hash=chain_hash,
        received_at=received_at,
    )

    obj_key = item_object_key(user_id, case.id, meta.item_id)
    try:
        await anyio.to_thread.run_sync(_put_object_sync, s3, bucket, obj_key, ciphertext)
    except (BotoCoreError, ClientError, OSError) as exc:
        log.error("vault_blob_put_failed", exc_type=type(exc).__name__)
        raise ProblemError(
            503,
            "storage_unavailable",
            detail="Could not store encrypted blob. Try again.",
        ) from None

    item = EvidenceItem(
        id=meta.item_id,
        case_id=case.id,
        user_id=user_id,
        seq=seq,
        source=meta.source,
        ciphertext_ref=obj_key,
        wrapped_item_key=meta.wrapped_item_key,
        sender_ct=meta.sender_ct,
        sender_tag=meta.sender_tag,
        captured_at=meta.captured_at,
        category=meta.category,
        severity=meta.severity,
        reason_codes=[str(c) for c in meta.reason_codes],
        item_hash=meta.item_hash,
        prev_chain_hash=prev_hash,
        chain_hash=chain_hash,
        size_bytes=len(ciphertext),
        mime=meta.mime,
    )
    receipt = ChainReceipt(
        id=new_id(),
        case_id=case.id,
        user_id=user_id,
        seq=seq,
        chain_hash=chain_hash,
        received_at=received_at,
        signature=receipt_data.signature,
        key_id=receipt_data.key_id,
    )
    case.next_seq = seq + 1
    case.last_chain_hash = chain_hash
    db.add(item)
    db.add(receipt)

    try:
        await db.flush()
    except IntegrityError:
        with contextlib.suppress(Exception):
            await anyio.to_thread.run_sync(_delete_object_sync, s3, bucket, obj_key)
        raise ProblemError(409, "seq_conflict", detail="Concurrent item conflict.") from None
    except Exception:
        with contextlib.suppress(Exception):
            await anyio.to_thread.run_sync(_delete_object_sync, s3, bucket, obj_key)
        raise

    await audit(
        db,
        actor_kind="user",
        actor_id=user_id,
        action="vault.item.create",
        target_kind="evidence_item",
        target_id=item.id,
        meta={"case_id": str(case.id), "seq": seq, "size_bytes": item.size_bytes},
    )
    log.info("vault_item_appended", seq=seq, size_bytes=item.size_bytes)
    return item, receipt


async def list_items(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    case_id: uuid.UUID,
    severity: str | None = None,
    category: str | None = None,
    source: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    sender_tag: bytes | None = None,
    limit: int = 100,
) -> list[EvidenceItem]:
    await _get_owned_case(db, user_id, case_id)
    stmt = select(EvidenceItem).where(
        EvidenceItem.case_id == case_id,
        EvidenceItem.user_id == user_id,
    )
    if severity is not None:
        stmt = stmt.where(EvidenceItem.severity == severity)
    if category is not None:
        stmt = stmt.where(EvidenceItem.category == category)
    if source is not None:
        stmt = stmt.where(EvidenceItem.source == source)
    if since is not None:
        stmt = stmt.where(EvidenceItem.captured_at >= since)
    if until is not None:
        stmt = stmt.where(EvidenceItem.captured_at <= until)
    if sender_tag is not None:
        stmt = stmt.where(EvidenceItem.sender_tag == sender_tag)
    stmt = stmt.order_by(EvidenceItem.seq.asc()).limit(limit)
    return list((await db.execute(stmt)).scalars().all())


async def get_item_blob(
    db: AsyncSession,
    s3: S3Client,
    bucket: str,
    *,
    user_id: uuid.UUID,
    item_id: uuid.UUID,
) -> bytes:
    item = await _get_owned_item(db, user_id, item_id)
    try:
        return await anyio.to_thread.run_sync(_get_object_sync, s3, bucket, item.ciphertext_ref)
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code", "")
        if code in ("NoSuchKey", "404", "NotFound"):
            raise ProblemError(404, "blob_not_found") from None
        log.error("vault_blob_get_failed", exc_type=type(exc).__name__)
        raise ProblemError(503, "storage_unavailable") from None
    except (BotoCoreError, OSError) as exc:
        log.error("vault_blob_get_failed", exc_type=type(exc).__name__)
        raise ProblemError(503, "storage_unavailable") from None


async def delete_item(
    db: AsyncSession,
    s3: S3Client,
    bucket: str,
    *,
    user_id: uuid.UUID,
    item_id: uuid.UUID,
) -> None:
    item = await _get_owned_item(db, user_id, item_id)
    try:
        await anyio.to_thread.run_sync(_delete_object_sync, s3, bucket, item.ciphertext_ref)
    except (BotoCoreError, ClientError, OSError) as exc:
        log.error("vault_blob_delete_failed", exc_type=type(exc).__name__)
        raise ProblemError(
            503,
            "storage_unavailable",
            detail="Could not delete encrypted blob. Try again.",
        ) from None
    await db.execute(
        delete(EvidenceItem).where(EvidenceItem.id == item.id, EvidenceItem.user_id == user_id)
    )
    await audit(
        db,
        actor_kind="user",
        actor_id=user_id,
        action="vault.item.delete",
        target_kind="evidence_item",
        target_id=item.id,
        meta={"case_id": str(item.case_id), "seq": item.seq},
    )


@dataclass(frozen=True, slots=True)
class CaseChainData:
    case: Case
    items: list[EvidenceItem]
    receipts: list[ChainReceipt]
    verify_result: ChainVerifyResult
    server_verify_key: bytes
    key_id: str


async def get_case_chain(
    db: AsyncSession,
    signing_key: SigningKey,
    *,
    user_id: uuid.UUID,
    case_id: uuid.UUID,
) -> CaseChainData:
    case = await _get_owned_case(db, user_id, case_id)
    items = list(
        (
            await db.execute(
                select(EvidenceItem)
                .where(EvidenceItem.case_id == case.id, EvidenceItem.user_id == user_id)
                .order_by(EvidenceItem.seq.asc())
            )
        )
        .scalars()
        .all()
    )
    receipts = list(
        (
            await db.execute(
                select(ChainReceipt)
                .where(ChainReceipt.case_id == case.id, ChainReceipt.user_id == user_id)
                .order_by(ChainReceipt.seq.asc())
            )
        )
        .scalars()
        .all()
    )
    entries = [
        ChainEntry(
            seq=it.seq,
            item_id=it.id,
            item_hash=it.item_hash,
            prev_chain_hash=it.prev_chain_hash,
            chain_hash=it.chain_hash,
            captured_at=it.captured_at,
        )
        for it in items
    ]
    verify_result = verify_chain(
        case.genesis_hash,
        entries,
        expected_last_hash=case.last_chain_hash,
        expected_count=case.next_seq - 1,
    )
    vk_bytes = bytes(signing_key.verify_key)
    return CaseChainData(
        case=case,
        items=items,
        receipts=receipts,
        verify_result=verify_result,
        server_verify_key=vk_bytes,
        key_id=key_id_for(vk_bytes),
    )

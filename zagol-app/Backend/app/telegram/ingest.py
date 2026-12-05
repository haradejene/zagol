"""Transient classify-then-seal helper for Telegram forwards and /api/v1/ingest.

Uses S5's `app/vault` crypto, chain, and receipt primitives: plaintext exists only in memory
during one request, is sealed to her X25519 public key from `key_bags`, uploaded to S3 as
ciphertext, and discarded immediately.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Literal

import nacl.secret
from nacl.signing import SigningKey
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.fusion import DetectResult
from app.core.errors import ProblemError
from app.core.ids import new_id
from app.core.storage import delete_prefix, user_prefix
from app.core.time import utcnow
from app.db.models.auth import KeyBag
from app.db.models.vault import Case
from app.vault.chain import format_utc_ms
from app.vault.crypto import (
    aead_encrypt,
    build_item_aad,
    generate_item_key,
    seal_to_public_key,
    zeroize,
)
from app.vault.schemas import ItemMetadataIn
from app.vault.service import append_item, create_case

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client

ItemSource = Literal["telegram", "share"]
SALT_LEN = 16
MAX_INGEST_BYTES = 1_048_576


@dataclass(frozen=True, slots=True)
class SealedIngestResult:
    case_id: uuid.UUID
    item_id: uuid.UUID
    seq: int
    item_hash: str
    chain_hash: str
    receipt_signature_b64: str
    key_id: str
    captured_at: datetime


def encrypt_chat_id(chat_id: int, secret_key: bytes) -> bytes:
    box = nacl.secret.SecretBox(hashlib.sha256(secret_key).digest())
    return bytes(box.encrypt(str(chat_id).encode("ascii")))


def decrypt_chat_id(ct: bytes, secret_key: bytes) -> int:
    box = nacl.secret.SecretBox(hashlib.sha256(secret_key).digest())
    return int(box.decrypt(ct).decode("ascii"))


def _top_category(result: DetectResult) -> str:
    if not result.categories:
        return "other"
    top = max(result.categories, key=lambda c: result.categories[c])
    allowed = {
        "sextortion",
        "threat",
        "harassment",
        "doxxing_threat",
        "stalking",
        "impersonation",
    }
    return top if top in allowed else "other"


async def _get_or_create_case(
    db: AsyncSession, user_id: uuid.UUID, case_id: uuid.UUID | None, public_key: bytes
) -> Case:
    if case_id is not None:
        row = await db.scalar(select(Case).where(Case.id == case_id, Case.user_id == user_id))
        if row is None:
            raise ProblemError(404, "case_not_found")
        return row
    existing = await db.scalar(
        select(Case)
        .where(Case.user_id == user_id, Case.status == "open")
        .order_by(Case.created_at.asc())
        .limit(1)
    )
    if existing is not None:
        return existing
    title_ct = seal_to_public_key(b"telegram-inbox", public_key)
    case, _ = await create_case(db, user_id=user_id, title_ct=title_ct)
    return case


async def seal_and_append_transient(
    db: AsyncSession,
    *,
    s3: S3Client,
    bucket: str,
    signing_key: SigningKey,
    user_id: uuid.UUID,
    text: str,
    detection: DetectResult,
    source: ItemSource,
    case_id: uuid.UUID | None = None,
    sender_hint: str | None = None,
    chat_ref: str | None = None,
    captured_at: datetime | None = None,
) -> SealedIngestResult:
    """Seal plaintext to her X25519 public key and append to the S5 vault chain."""
    bag = await db.scalar(select(KeyBag).where(KeyBag.user_id == user_id))
    if bag is None:
        raise ProblemError(
            409,
            "keybag_required",
            detail="Create a key bag before saving items to the vault.",
        )

    pub = bytes(bag.public_key)
    case = await _get_or_create_case(db, user_id, case_id, pub)
    now = captured_at or utcnow()
    item_id = new_id()
    salt = os.urandom(SALT_LEN)

    envelope: dict[str, object] = {
        "v": 1,
        "salt": base64.urlsafe_b64encode(salt).rstrip(b"=").decode("ascii"),
        "source": source,
        "captured_at": format_utc_ms(now),
        "text": text,
    }
    if sender_hint:
        envelope["sender_hint"] = sender_hint
    if chat_ref:
        envelope["chat_ref"] = chat_ref
    envelope_bytes = json.dumps(
        envelope, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")

    item_hash = hashlib.sha256(salt + envelope_bytes).hexdigest()
    item_key_buf = bytearray(generate_item_key())
    try:
        aad = build_item_aad(item_id, case.id, user_id)
        ciphertext = aead_encrypt(envelope_bytes, aad=aad, key=bytes(item_key_buf))
        wrapped_key = seal_to_public_key(bytes(item_key_buf), pub)
    finally:
        zeroize(item_key_buf)

    meta = ItemMetadataIn(
        item_id=item_id,
        source=source,
        wrapped_item_key=base64.urlsafe_b64encode(wrapped_key).rstrip(b"=").decode("ascii"),
        captured_at=now,
        category=_top_category(detection),
        severity=detection.severity.label,
        reason_codes=list(detection.reason_codes),
        item_hash=item_hash,
        mime="application/json",
    )
    _item, receipt = await append_item(
        db,
        s3,
        bucket,
        signing_key,
        user_id=user_id,
        case_id=case.id,
        meta=meta,
        ciphertext=ciphertext,
        max_bytes=MAX_INGEST_BYTES,
    )
    return SealedIngestResult(
        case_id=case.id,
        item_id=item_id,
        seq=receipt.seq,
        item_hash=item_hash,
        chain_hash=receipt.chain_hash,
        receipt_signature_b64=base64.urlsafe_b64encode(bytes(receipt.signature))
        .rstrip(b"=")
        .decode("ascii"),
        key_id=receipt.key_id,
        captured_at=now,
    )


async def delete_user_vault_data(
    db: AsyncSession, s3: S3Client, bucket: str, user_id: uuid.UUID
) -> int:
    """Delete all vault cases/items/receipts and S3 blobs for `user_id` (/delete_all)."""
    from sqlalchemy import delete, func

    await delete_prefix(s3, bucket, user_prefix(user_id))
    count = await db.scalar(select(func.count()).select_from(Case).where(Case.user_id == user_id))
    await db.execute(delete(Case).where(Case.user_id == user_id))
    await db.flush()
    return int(count or 0)

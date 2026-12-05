"""Telegram group protection (FR-TG-3, FR-TG-4, FR-TG-5).

Default mode: `flag_only` ("flag and notify admins, review before delete").
If deletion is configured/triggered, a sealed copy is saved to the owner's vault BEFORE any
deletion. Every action writes an `audit_logs` record with no message content.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from nacl.signing import SigningKey
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.detect import Detector
from app.ai.reasons import Severity
from app.auth.tokens import identifier_hash
from app.core.audit import record as audit
from app.core.ids import new_id
from app.db.models.telegram import TelegramGroupConfig
from app.telegram.ingest import seal_and_append_transient

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client

_SENSITIVITY_TO_SEV: Final[dict[str, Severity]] = {
    "low": Severity.LOW,
    "medium": Severity.MEDIUM,
    "high": Severity.HIGH,
    "critical": Severity.CRITICAL,
}


@dataclass(frozen=True, slots=True)
class GroupEvaluation:
    flagged: bool
    severity: Severity
    mode: str
    sealed_before_delete: bool = False


async def configure_group(
    db: AsyncSession,
    *,
    pepper: bytes,
    chat_id: int,
    owner_user_id: uuid.UUID,
    sensitivity: str = "medium",
    mode: str = "flag_only",
) -> TelegramGroupConfig:
    if sensitivity not in _SENSITIVITY_TO_SEV:
        sensitivity = "medium"
    if mode not in ("flag_only", "review_before_delete"):
        mode = "flag_only"

    chat_hash = identifier_hash(pepper, "tg_group", str(chat_id))
    existing = await db.scalar(
        select(TelegramGroupConfig).where(TelegramGroupConfig.telegram_chat_id_hash == chat_hash)
    )
    if existing is not None:
        existing.owner_user_id = owner_user_id
        existing.sensitivity = sensitivity
        existing.mode = mode
        await db.flush()
        return existing

    cfg = TelegramGroupConfig(
        id=new_id(),
        telegram_chat_id_hash=chat_hash,
        owner_user_id=owner_user_id,
        sensitivity=sensitivity,
        mode=mode,
    )
    db.add(cfg)
    await db.flush()
    return cfg


async def evaluate_group_message(
    db: AsyncSession,
    *,
    pepper: bytes,
    detector: Detector,
    s3: S3Client,
    bucket: str,
    signing_key: SigningKey,
    chat_id: int,
    text: str,
    sender_hint: str | None = None,
) -> GroupEvaluation:
    chat_hash = identifier_hash(pepper, "tg_group", str(chat_id))
    cfg = await db.scalar(
        select(TelegramGroupConfig).where(TelegramGroupConfig.telegram_chat_id_hash == chat_hash)
    )
    if cfg is None:
        return GroupEvaluation(flagged=False, severity=Severity.NONE, mode="flag_only")

    detection = detector.detect(text)
    threshold = _SENSITIVITY_TO_SEV.get(cfg.sensitivity, Severity.MEDIUM)
    if detection.severity < threshold:
        return GroupEvaluation(flagged=False, severity=detection.severity, mode=cfg.mode)

    sealed = False
    if cfg.mode == "review_before_delete":
        # FR-TG-4: always seal a copy to her vault BEFORE any deletion/hiding action.
        await seal_and_append_transient(
            db,
            s3=s3,
            bucket=bucket,
            signing_key=signing_key,
            user_id=cfg.owner_user_id,
            text=text,
            detection=detection,
            source="telegram",
            sender_hint=sender_hint,
            chat_ref=f"tg_group:{chat_hash.hex()[:12]}",
        )
        sealed = True

    await audit(
        db,
        actor_kind="system",
        actor_id=cfg.owner_user_id,
        action="telegram_group_flag",
        target_kind="telegram_group",
        target_id=cfg.id,
        meta={
            "severity": detection.severity.label,
            "mode": cfg.mode,
            "sealed": sealed,
            "reason_codes": list(detection.reason_codes),
        },
    )
    return GroupEvaluation(
        flagged=True,
        severity=detection.severity,
        mode=cfg.mode,
        sealed_before_delete=sealed,
    )

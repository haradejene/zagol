"""Tier 2 verification tables (ARCHITECTURE section 4, SRS 4.3 FR-REG-5..11, FR-ADM-1..2).

- `partner_qr_tokens`: one-time tokens created by an active organisation member (advocate/manager)
  and redeemed by a Tier 1 user (standard or guardian/school pathway for under-18). Stored only as
  HMAC hash; raw token is shown once.
- `verification_records`: one row per verification attempt across `partner_qr`, `vouch`, or
  `id_liveness`. ID and selfie images live ONLY in the isolated `s3_id_bucket` with TTL (default
  24 h, hard max 7 days) and are deleted at decision (along with ephemeral `ocr_fields`).
- `verification_vouches`: individual Tier 2 member vouches toward a pending `vouch` record (two
  distinct verified members required; self-vouching forbidden).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    LargeBinary,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.models._common import created_at, uuid_pk
from app.db.models.auth import user_fk

VERIFICATION_ROUTES = ("partner_qr", "vouch", "id_liveness")
VERIFICATION_STATUSES = ("pending", "in_review", "approved", "rejected", "expired", "revoked")
QR_PATHWAYS = ("standard", "guardian_minor")


class PartnerQrToken(Base):
    __tablename__ = "partner_qr_tokens"

    id: Mapped[uuid.UUID] = uuid_pk()
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    token_hash: Mapped[bytes] = mapped_column(LargeBinary, nullable=False, unique=True)
    pathway: Mapped[str] = mapped_column(String(24), nullable=False, server_default="standard")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    redeemed_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    redeemed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = created_at()

    __table_args__ = (
        CheckConstraint(f"pathway IN {QR_PATHWAYS}", name="pathway"),
        CheckConstraint("octet_length(token_hash) = 32", name="token_hash_len"),
        Index("ix_partner_qr_tokens_org_id", "org_id"),
        Index("ix_partner_qr_tokens_expires_at", "expires_at"),
    )


class VerificationRecord(Base):
    __tablename__ = "verification_records"

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = user_fk()
    route: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="pending")
    pathway: Mapped[str | None] = mapped_column(String(24))
    org_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="SET NULL")
    )
    provider: Mapped[str | None] = mapped_column(String(32))
    simulated: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    vouch_code_hash: Mapped[bytes | None] = mapped_column(LargeBinary, unique=True)
    liveness_challenge: Mapped[str | None] = mapped_column(String(32))
    liveness_passed: Mapped[bool | None] = mapped_column(Boolean)
    sex_field: Mapped[str | None] = mapped_column(String(16))
    # Ephemeral OCR fields during in_review only; cleared to NULL at decision/expiry.
    ocr_fields: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    match_score: Mapped[float | None] = mapped_column(Float)
    id_image_key: Mapped[str | None] = mapped_column(String(255))
    selfie_image_key: Mapped[str | None] = mapped_column(String(255))
    images_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    images_deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reason_code: Mapped[str | None] = mapped_column(String(64))
    retry_guidance_key: Mapped[str | None] = mapped_column(String(64))
    reviewer_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = created_at()
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint(f"route IN {VERIFICATION_ROUTES}", name="route"),
        CheckConstraint(f"status IN {VERIFICATION_STATUSES}", name="status"),
        CheckConstraint(
            "pathway IS NULL OR pathway IN ('standard', 'guardian_minor')", name="pathway"
        ),
        CheckConstraint(
            "match_score IS NULL OR (match_score >= 0.0 AND match_score <= 1.0)",
            name="match_score_range",
        ),
        CheckConstraint(
            "vouch_code_hash IS NULL OR octet_length(vouch_code_hash) = 32",
            name="vouch_code_hash_len",
        ),
        Index("ix_verification_records_user_id", "user_id"),
        Index("ix_verification_records_status_created", "status", "created_at"),
        Index("ix_verification_records_images_expires", "images_expires_at"),
    )


class VerificationVouch(Base):
    __tablename__ = "verification_vouches"

    id: Mapped[uuid.UUID] = uuid_pk()
    verification_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("verification_records.id", ondelete="CASCADE"),
        nullable=False,
    )
    subject_user_id: Mapped[uuid.UUID] = user_fk()
    voucher_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = created_at()

    __table_args__ = (
        CheckConstraint("subject_user_id <> voucher_user_id", name="no_self_vouch"),
        UniqueConstraint(
            "verification_id", "voucher_user_id", name="uq_verification_vouches_record_voucher"
        ),
        Index("ix_verification_vouches_subject_user_id", "subject_user_id"),
    )

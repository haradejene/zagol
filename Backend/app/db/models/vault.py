"""Vault tables: cases, evidence_items, chain_receipts (ARCHITECTURE section 4, plan 010).

All plaintext remains client-side; the DB holds encrypted `title_ct`, encrypted `sender_ct`,
keyed `sender_tag`, `wrapped_item_key` sealed boxes, S3 keys (`ciphertext_ref`), hash chain
digests, and Ed25519 receipts. Every table cascades when its owning user or case is deleted.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.models._common import created_at, updated_at, uuid_pk
from app.db.models.auth import user_fk

CASE_STATUSES = ("open", "archived", "shared")
SHARE_MODES = ("none", "anonymous", "identified")
ITEM_SOURCES = ("app", "telegram", "share")
ITEM_CATEGORIES = (
    "sextortion",
    "threat",
    "harassment",
    "doxxing_threat",
    "stalking",
    "impersonation",
    "other",
)
ITEM_SEVERITIES = ("none", "low", "medium", "high", "critical")


class Case(Base):
    __tablename__ = "cases"

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = user_fk()
    title_ct: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="open")
    share_mode: Mapped[str] = mapped_column(String(16), nullable=False, server_default="none")
    insight_opt_in: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    insight_contributed: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    genesis_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    last_chain_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    next_seq: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    # Her private case notes (FR-EVD-9): client-encrypted, outside the evidence chain and packs.
    notes_ct: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    notes_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = created_at()
    updated_at: Mapped[datetime] = updated_at()

    __table_args__ = (
        CheckConstraint(f"status IN {CASE_STATUSES}", name="status"),
        CheckConstraint(f"share_mode IN {SHARE_MODES}", name="share_mode"),
        CheckConstraint("char_length(genesis_hash) = 64", name="genesis_hash_len"),
        CheckConstraint("char_length(last_chain_hash) = 64", name="last_chain_hash_len"),
        CheckConstraint("next_seq >= 1", name="next_seq_positive"),
        Index("ix_cases_user_id", "user_id"),
    )


class EvidenceItem(Base):
    __tablename__ = "evidence_items"

    id: Mapped[uuid.UUID] = uuid_pk()
    case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cases.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = user_fk()
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    source: Mapped[str] = mapped_column(String(16), nullable=False, server_default="app")
    ciphertext_ref: Mapped[str] = mapped_column(String(255), nullable=False)
    wrapped_item_key: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    sender_ct: Mapped[bytes | None] = mapped_column(LargeBinary)
    sender_tag: Mapped[bytes | None] = mapped_column(LargeBinary)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    reason_codes: Mapped[list[str]] = mapped_column(
        ARRAY(String(48)), nullable=False, server_default=text("'{}'::varchar[]")
    )
    item_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    prev_chain_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    chain_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    mime: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = created_at()

    __table_args__ = (
        CheckConstraint("seq >= 1", name="seq_positive"),
        CheckConstraint(f"source IN {ITEM_SOURCES}", name="source"),
        CheckConstraint(f"category IN {ITEM_CATEGORIES}", name="category"),
        CheckConstraint(f"severity IN {ITEM_SEVERITIES}", name="severity"),
        CheckConstraint("char_length(item_hash) = 64", name="item_hash_len"),
        CheckConstraint("char_length(prev_chain_hash) = 64", name="prev_chain_hash_len"),
        CheckConstraint("char_length(chain_hash) = 64", name="chain_hash_len"),
        CheckConstraint("size_bytes >= 0", name="size_bytes_non_negative"),
        UniqueConstraint("case_id", "seq", name="uq_evidence_items_case_id_seq"),
        Index("ix_evidence_items_case_id", "case_id"),
        Index("ix_evidence_items_user_id", "user_id"),
    )


class ChainReceipt(Base):
    __tablename__ = "chain_receipts"

    id: Mapped[uuid.UUID] = uuid_pk()
    case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cases.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = user_fk()
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    chain_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    signature: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    key_id: Mapped[str] = mapped_column(String(32), nullable=False)

    __table_args__ = (
        CheckConstraint("seq >= 1", name="seq_positive"),
        CheckConstraint("char_length(chain_hash) = 64", name="chain_hash_len"),
        CheckConstraint("octet_length(signature) = 64", name="signature_len"),
        UniqueConstraint("case_id", "seq", name="uq_chain_receipts_case_id_seq"),
        Index("ix_chain_receipts_case_id", "case_id"),
        Index("ix_chain_receipts_user_id", "user_id"),
    )

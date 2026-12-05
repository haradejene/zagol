"""Photo Shield & Code Red tables: protected_hashes, group_blocklists, takedown_logs."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    LargeBinary,
    String,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.models._common import created_at, uuid_pk
from app.db.models.auth import user_fk

HASH_ALGOS = ("dhash", "pdq")
PLATFORMS = ("tiktok", "facebook", "instagram", "telegram", "youtube")


class ProtectedHash(Base):
    __tablename__ = "protected_hashes"

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = user_fk()
    algo: Mapped[str] = mapped_column(String(16), nullable=False, server_default="dhash")
    hash: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    label_ct: Mapped[bytes | None] = mapped_column(LargeBinary)
    share_with_groups: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    created_at: Mapped[datetime] = created_at()

    __table_args__ = (
        CheckConstraint(f"algo IN {HASH_ALGOS}", name="algo"),
        CheckConstraint("octet_length(hash) IN (8, 32)", name="hash_len"),
        Index("ix_protected_hashes_user_id", "user_id"),
    )


class GroupBlocklist(Base):
    __tablename__ = "group_blocklists"

    id: Mapped[uuid.UUID] = uuid_pk()
    telegram_chat_id_hash: Mapped[bytes] = mapped_column(LargeBinary, nullable=False, unique=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    created_by: Mapped[uuid.UUID] = user_fk()
    created_at: Mapped[datetime] = created_at()

    __table_args__ = (
        CheckConstraint("octet_length(telegram_chat_id_hash) = 32", name="chat_hash_len"),
        Index("ix_group_blocklists_created_by", "created_by"),
    )


class TakedownLog(Base):
    __tablename__ = "takedown_logs"

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = user_fk()
    case_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cases.id", ondelete="SET NULL")
    )
    platform: Mapped[str] = mapped_column(String(24), nullable=False)
    sent_at: Mapped[datetime] = created_at()
    followup_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    note_ct: Mapped[bytes | None] = mapped_column(LargeBinary)

    __table_args__ = (
        CheckConstraint(f"platform IN {PLATFORMS}", name="platform"),
        Index("ix_takedown_logs_user_id", "user_id"),
    )

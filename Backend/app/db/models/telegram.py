"""Telegram bot tables: telegram_links and telegram_group_configs (ARCHITECTURE section 4)."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, Index, LargeBinary, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.models._common import created_at, updated_at, uuid_pk
from app.db.models.auth import user_fk

GROUP_SENSITIVITIES = ("low", "medium", "high", "critical")
GROUP_MODES = ("flag_only", "review_before_delete")


class TelegramLink(Base):
    __tablename__ = "telegram_links"

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = user_fk()
    telegram_user_id_hash: Mapped[bytes] = mapped_column(LargeBinary, nullable=False, unique=True)
    chat_id_ct: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    linked_at: Mapped[datetime] = created_at()
    unlinked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint("octet_length(telegram_user_id_hash) = 32", name="tg_user_hash_len"),
        Index("ix_telegram_links_user_id", "user_id"),
    )


class TelegramGroupConfig(Base):
    __tablename__ = "telegram_group_configs"

    id: Mapped[uuid.UUID] = uuid_pk()
    telegram_chat_id_hash: Mapped[bytes] = mapped_column(LargeBinary, nullable=False, unique=True)
    owner_user_id: Mapped[uuid.UUID] = user_fk()
    sensitivity: Mapped[str] = mapped_column(String(16), nullable=False, server_default="medium")
    mode: Mapped[str] = mapped_column(String(24), nullable=False, server_default="flag_only")
    stage2_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    created_at: Mapped[datetime] = created_at()
    updated_at: Mapped[datetime] = updated_at()

    __table_args__ = (
        CheckConstraint("octet_length(telegram_chat_id_hash) = 32", name="tg_chat_hash_len"),
        CheckConstraint(f"sensitivity IN {GROUP_SENSITIVITIES}", name="sensitivity"),
        CheckConstraint(f"mode IN {GROUP_MODES}", name="mode"),
        Index("ix_telegram_group_configs_owner_user_id", "owner_user_id"),
    )

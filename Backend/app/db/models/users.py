"""users: pseudonymous accounts. No real names, no raw phone numbers (ARCHITECTURE section 4)."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, Index, SmallInteger, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.models._common import created_at, updated_at, uuid_pk

LANGUAGES = ("am", "om", "en", "ti")
USER_STATUSES = ("active", "locked", "suspended")


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = uuid_pk()
    pseudonym: Mapped[str] = mapped_column(String(64), nullable=False)
    tier: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default=text("1"))
    language: Mapped[str] = mapped_column(String(8), nullable=False, server_default="en")
    trust_level: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default=text("0"))
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="active")
    created_at: Mapped[datetime] = created_at()
    updated_at: Mapped[datetime] = updated_at()

    __table_args__ = (
        CheckConstraint("tier BETWEEN 0 AND 2", name="tier"),
        CheckConstraint("trust_level BETWEEN 0 AND 100", name="trust_level"),
        CheckConstraint(f"language IN {LANGUAGES}", name="language"),
        CheckConstraint(f"status IN {USER_STATUSES}", name="status"),
        Index("ix_users_pseudonym", "pseudonym"),
    )

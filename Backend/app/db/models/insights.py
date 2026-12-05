"""Opt-in aggregate insight events (ARCHITECTURE section 4, SRS 4.13)."""

from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    String,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.models._common import created_at, uuid_pk

ABUSE_TYPES = (
    "sextortion",
    "threat",
    "harassment",
    "doxxing_threat",
    "stalking",
    "impersonation",
    "other",
)
SEVERITIES = ("low", "medium", "high", "critical")
PLATFORMS = ("facebook", "instagram", "tiktok", "telegram", "whatsapp", "x", "youtube", "other")
REGIONS = (
    "addis_ababa",
    "afar",
    "amhara",
    "benishangul_gumuz",
    "central_ethiopia",
    "dire_dawa",
    "gambela",
    "harari",
    "oromia",
    "sidama",
    "somali",
    "south_ethiopia",
    "southwest_ethiopia",
    "tigray",
    "other",
)
LANGUAGES = ("am", "om", "en", "ti")


class InsightEvent(Base):
    """One anonymous contribution scoped only to its recipient organization.

    The event deliberately has no user or case foreign key and contains no free text.
    """

    __tablename__ = "insight_events"

    id: Mapped[uuid.UUID] = uuid_pk()
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
    )
    abuse_type: Mapped[str] = mapped_column(String(32), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    platform: Mapped[str] = mapped_column(String(16), nullable=False)
    region_coarse: Mapped[str] = mapped_column(String(32), nullable=False)
    week: Mapped[date] = mapped_column(Date, nullable=False)
    language: Mapped[str] = mapped_column(String(8), nullable=False)
    synthetic: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    created_at: Mapped[datetime] = created_at()

    __table_args__ = (
        CheckConstraint(f"abuse_type IN {ABUSE_TYPES}", name="abuse_type"),
        CheckConstraint(f"severity IN {SEVERITIES}", name="severity"),
        CheckConstraint(f"platform IN {PLATFORMS}", name="platform"),
        CheckConstraint(f"region_coarse IN {REGIONS}", name="region_coarse"),
        CheckConstraint(f"language IN {LANGUAGES}", name="language"),
        CheckConstraint("EXTRACT(ISODOW FROM week) = 1", name="week_monday"),
        Index("ix_insight_events_org_week", "org_id", "week"),
    )

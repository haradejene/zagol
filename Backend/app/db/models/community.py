"""Verified-member community chat records (SRS 4.14)."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.models._common import created_at, uuid_pk

COMMUNITY_ROOMS = ("support", "legal_rights", "tech_safety")
COMMUNITY_MESSAGE_RETENTION_DAYS = 30
MEMBERSHIP_STATUSES = ("active", "suspended")
MESSAGE_STATUSES = ("visible", "deleted", "removed")
REPORT_REASONS = ("harassment", "privacy", "unsafe_advice", "other")
REPORT_STATUSES = ("pending", "dismissed", "removed", "member_suspended")
MEMBER_ACTIONS = ("mute", "block")


class CommunityMembership(Base):
    __tablename__ = "community_memberships"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    rules_version: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="active")
    joined_at: Mapped[datetime] = created_at()
    suspended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    suspended_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )

    __table_args__ = (
        CheckConstraint(f"status IN {MEMBERSHIP_STATUSES}", name="status"),
        Index("ix_community_memberships_status", "status"),
    )


class CommunityMessage(Base):
    __tablename__ = "community_messages"

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    room_id: Mapped[str] = mapped_column(String(32), nullable=False)
    body: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="visible")
    created_at: Mapped[datetime] = created_at()
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint(f"room_id IN {COMMUNITY_ROOMS}", name="room_id"),
        CheckConstraint(f"status IN {MESSAGE_STATUSES}", name="status"),
        CheckConstraint("length(body) <= 2000", name="body_length"),
        Index("ix_community_messages_room_created", "room_id", "created_at"),
        Index("ix_community_messages_expires_at", "expires_at"),
        Index("ix_community_messages_user_id", "user_id"),
    )


class CommunityReport(Base):
    __tablename__ = "community_reports"

    id: Mapped[uuid.UUID] = uuid_pk()
    message_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("community_messages.id", ondelete="CASCADE"), nullable=False
    )
    reporter_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    reason: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, server_default="pending")
    created_at: Mapped[datetime] = created_at()
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )

    __table_args__ = (
        CheckConstraint(f"reason IN {REPORT_REASONS}", name="reason"),
        CheckConstraint(f"status IN {REPORT_STATUSES}", name="status"),
        UniqueConstraint("message_id", "reporter_id", name="uq_community_reports_message_reporter"),
        Index("ix_community_reports_status_created", "status", "created_at"),
    )


class CommunityMemberAction(Base):
    __tablename__ = "community_member_actions"

    id: Mapped[uuid.UUID] = uuid_pk()
    owner_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    target_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    room_id: Mapped[str] = mapped_column(String(32), nullable=False)
    action: Mapped[str] = mapped_column(String(16), nullable=False)
    created_at: Mapped[datetime] = created_at()

    __table_args__ = (
        CheckConstraint("owner_id <> target_user_id", name="not_self"),
        CheckConstraint(f"room_id IN {COMMUNITY_ROOMS}", name="room_id"),
        CheckConstraint(f"action IN {MEMBER_ACTIONS}", name="action"),
        UniqueConstraint(
            "owner_id",
            "target_user_id",
            "room_id",
            "action",
            name="uq_community_member_actions_owner_target_room_action",
        ),
        Index("ix_community_member_actions_owner_room", "owner_id", "room_id"),
    )

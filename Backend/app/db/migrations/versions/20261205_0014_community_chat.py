"""Verified-member community chat.

Revision ID: 0014
Revises: 0013
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "community_memberships",
        sa.Column(
            "user_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("rules_version", sa.String(32), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="active"),
        sa.Column("joined_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("suspended_at", sa.DateTime(timezone=True)),
        sa.Column(
            "suspended_by",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
        ),
        sa.CheckConstraint(
            "status IN ('active', 'suspended')", name="ck_community_memberships_status"
        ),
    )
    op.create_index(
        "ix_community_memberships_status", "community_memberships", ["status"]
    )
    op.create_table(
        "community_messages",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("room_id", sa.String(32), nullable=False),
        sa.Column("body", sa.Text()),
        sa.Column("status", sa.String(16), nullable=False, server_default="visible"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("removed_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "room_id IN ('support', 'legal_rights', 'tech_safety')",
            name="ck_community_messages_room_id",
        ),
        sa.CheckConstraint(
            "status IN ('visible', 'deleted', 'removed')", name="ck_community_messages_status"
        ),
        sa.CheckConstraint("length(body) <= 2000", name="ck_community_messages_body_length"),
    )
    op.create_index(
        "ix_community_messages_room_created",
        "community_messages",
        ["room_id", "created_at"],
    )
    op.create_index(
        "ix_community_messages_expires_at", "community_messages", ["expires_at"]
    )
    op.create_index("ix_community_messages_user_id", "community_messages", ["user_id"])
    op.create_table(
        "community_reports",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "message_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("community_messages.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "reporter_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("reason", sa.String(32), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="pending"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
        sa.Column(
            "reviewed_by",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
        ),
        sa.CheckConstraint(
            "reason IN ('harassment', 'privacy', 'unsafe_advice', 'other')",
            name="ck_community_reports_reason",
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'dismissed', 'removed', 'member_suspended')",
            name="ck_community_reports_status",
        ),
        sa.UniqueConstraint(
            "message_id", "reporter_id", name="uq_community_reports_message_reporter"
        ),
    )
    op.create_index(
        "ix_community_reports_status_created",
        "community_reports",
        ["status", "created_at"],
    )
    op.create_table(
        "community_member_actions",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "owner_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "target_user_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("room_id", sa.String(32), nullable=False),
        sa.Column("action", sa.String(16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint("owner_id <> target_user_id", name="ck_community_member_actions_not_self"),
        sa.CheckConstraint(
            "room_id IN ('support', 'legal_rights', 'tech_safety')",
            name="ck_community_member_actions_room_id",
        ),
        sa.CheckConstraint(
            "action IN ('mute', 'block')", name="ck_community_member_actions_action"
        ),
        sa.UniqueConstraint(
            "owner_id",
            "target_user_id",
            "room_id",
            "action",
            name="uq_community_member_actions_owner_target_room_action",
        ),
    )
    op.create_index(
        "ix_community_member_actions_owner_room",
        "community_member_actions",
        ["owner_id", "room_id"],
    )
    op.execute(
        "GRANT SELECT, INSERT, UPDATE, DELETE ON community_memberships, "
        "community_messages, community_reports, community_member_actions TO zagol_app"
    )


def downgrade() -> None:
    op.drop_table("community_member_actions")
    op.drop_table("community_reports")
    op.drop_table("community_messages")
    op.drop_table("community_memberships")

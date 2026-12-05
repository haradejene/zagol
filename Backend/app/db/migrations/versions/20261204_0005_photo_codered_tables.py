"""S11: protected_hashes, group_blocklists, takedown_logs.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-04
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "protected_hashes",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("algo", sa.String(16), nullable=False, server_default="dhash"),
        sa.Column("hash", sa.LargeBinary, nullable=False),
        sa.Column("label_ct", sa.LargeBinary),
        sa.Column("share_with_groups", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint("algo IN ('dhash', 'pdq')", name="ck_protected_hashes_algo"),
        sa.CheckConstraint("octet_length(hash) IN (8, 32)", name="ck_protected_hashes_hash_len"),
    )
    op.create_index("ix_protected_hashes_user_id", "protected_hashes", ["user_id"])

    op.create_table(
        "group_blocklists",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column("telegram_chat_id_hash", sa.LargeBinary, nullable=False, unique=True),
        sa.Column("enabled", sa.Boolean, nullable=False, server_default=sa.text("true")),
        sa.Column(
            "created_by",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "octet_length(telegram_chat_id_hash) = 32", name="ck_group_blocklists_chat_hash_len"
        ),
    )
    op.create_index("ix_group_blocklists_created_by", "group_blocklists", ["created_by"])

    op.create_table(
        "takedown_logs",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "case_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("cases.id", ondelete="SET NULL"),
        ),
        sa.Column("platform", sa.String(24), nullable=False),
        sa.Column(
            "sent_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")
        ),
        sa.Column("followup_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("note_ct", sa.LargeBinary),
        sa.CheckConstraint(
            "platform IN ('tiktok', 'facebook', 'instagram', 'telegram', 'youtube')",
            name="ck_takedown_logs_platform",
        ),
    )
    op.create_index("ix_takedown_logs_user_id", "takedown_logs", ["user_id"])

    for tbl in ("protected_hashes", "group_blocklists", "takedown_logs"):
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {tbl} TO zagol_app")


def downgrade() -> None:
    op.drop_table("takedown_logs")
    op.drop_table("group_blocklists")
    op.drop_table("protected_hashes")

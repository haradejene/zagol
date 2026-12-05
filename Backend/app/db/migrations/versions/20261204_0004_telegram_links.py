"""S10: Telegram links and group protection configs.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-04
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "telegram_links",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("telegram_user_id_hash", sa.LargeBinary, nullable=False, unique=True),
        sa.Column("chat_id_ct", sa.LargeBinary, nullable=False),
        sa.Column(
            "linked_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")
        ),
        sa.Column("unlinked_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "octet_length(telegram_user_id_hash) = 32", name="ck_telegram_links_tg_user_hash_len"
        ),
    )
    op.create_index("ix_telegram_links_user_id", "telegram_links", ["user_id"])

    op.create_table(
        "telegram_group_configs",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column("telegram_chat_id_hash", sa.LargeBinary, nullable=False, unique=True),
        sa.Column(
            "owner_user_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("sensitivity", sa.String(16), nullable=False, server_default="medium"),
        sa.Column("mode", sa.String(24), nullable=False, server_default="flag_only"),
        sa.Column("stage2_enabled", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "octet_length(telegram_chat_id_hash) = 32",
            name="ck_telegram_group_configs_tg_chat_hash_len",
        ),
        sa.CheckConstraint(
            "sensitivity IN ('low', 'medium', 'high', 'critical')",
            name="ck_telegram_group_configs_sensitivity",
        ),
        sa.CheckConstraint(
            "mode IN ('flag_only', 'review_before_delete')",
            name="ck_telegram_group_configs_mode",
        ),
    )
    op.create_index(
        "ix_telegram_group_configs_owner_user_id", "telegram_group_configs", ["owner_user_id"]
    )

    for tbl in ("telegram_links", "telegram_group_configs"):
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {tbl} TO zagol_app")


def downgrade() -> None:
    op.drop_table("telegram_group_configs")
    op.drop_table("telegram_links")

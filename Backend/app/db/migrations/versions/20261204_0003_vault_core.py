"""S5: vault cases, evidence items, and Ed25519 chain receipts.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-04
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP = "zagol_app"


def _ts(name: str, default: bool = True) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(
        name,
        sa.DateTime(timezone=True),
        nullable=False,
        server_default=sa.text("now()") if default else None,
    )


def upgrade() -> None:
    op.create_table(
        "cases",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("title_ct", sa.LargeBinary, nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="open"),
        sa.Column("share_mode", sa.String(16), nullable=False, server_default="none"),
        sa.Column("insight_opt_in", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.Column("genesis_hash", sa.String(64), nullable=False),
        sa.Column("last_chain_hash", sa.String(64), nullable=False),
        sa.Column("next_seq", sa.Integer, nullable=False, server_default=sa.text("1")),
        _ts("created_at"),
        _ts("updated_at"),
        sa.CheckConstraint("status IN ('open', 'archived', 'shared')", name="status"),
        sa.CheckConstraint("share_mode IN ('none', 'anonymous', 'identified')", name="share_mode"),
        sa.CheckConstraint("char_length(genesis_hash) = 64", name="genesis_hash_len"),
        sa.CheckConstraint("char_length(last_chain_hash) = 64", name="last_chain_hash_len"),
        sa.CheckConstraint("next_seq >= 1", name="next_seq_positive"),
    )
    op.create_index("ix_cases_user_id", "cases", ["user_id"])

    op.create_table(
        "evidence_items",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "case_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("cases.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("seq", sa.Integer, nullable=False),
        sa.Column("source", sa.String(16), nullable=False, server_default="app"),
        sa.Column("ciphertext_ref", sa.String(255), nullable=False),
        sa.Column("wrapped_item_key", sa.LargeBinary, nullable=False),
        sa.Column("sender_ct", sa.LargeBinary),
        sa.Column("sender_tag", sa.LargeBinary),
        _ts("captured_at", default=False),
        sa.Column("category", sa.String(32), nullable=False),
        sa.Column("severity", sa.String(16), nullable=False),
        sa.Column(
            "reason_codes",
            pg.ARRAY(sa.String(48)),
            nullable=False,
            server_default=sa.text("'{}'::varchar[]"),
        ),
        sa.Column("item_hash", sa.String(64), nullable=False),
        sa.Column("prev_chain_hash", sa.String(64), nullable=False),
        sa.Column("chain_hash", sa.String(64), nullable=False),
        sa.Column("size_bytes", sa.Integer, nullable=False),
        sa.Column("mime", sa.String(128), nullable=False),
        _ts("created_at"),
        sa.CheckConstraint("seq >= 1", name="seq_positive"),
        sa.CheckConstraint("source IN ('app', 'telegram', 'share')", name="source"),
        sa.CheckConstraint(
            "category IN ('sextortion', 'threat', 'harassment', 'doxxing_threat', "
            "'stalking', 'impersonation', 'other')",
            name="category",
        ),
        sa.CheckConstraint(
            "severity IN ('none', 'low', 'medium', 'high', 'critical')",
            name="severity",
        ),
        sa.CheckConstraint("char_length(item_hash) = 64", name="item_hash_len"),
        sa.CheckConstraint("char_length(prev_chain_hash) = 64", name="prev_chain_hash_len"),
        sa.CheckConstraint("char_length(chain_hash) = 64", name="chain_hash_len"),
        sa.CheckConstraint("size_bytes >= 0", name="size_bytes_non_negative"),
        sa.UniqueConstraint("case_id", "seq", name="uq_evidence_items_case_id_seq"),
    )
    op.create_index("ix_evidence_items_case_id", "evidence_items", ["case_id"])
    op.create_index("ix_evidence_items_user_id", "evidence_items", ["user_id"])

    op.create_table(
        "chain_receipts",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "case_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("cases.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("seq", sa.Integer, nullable=False),
        sa.Column("chain_hash", sa.String(64), nullable=False),
        _ts("received_at", default=False),
        sa.Column("signature", sa.LargeBinary, nullable=False),
        sa.Column("key_id", sa.String(32), nullable=False),
        sa.CheckConstraint("seq >= 1", name="seq_positive"),
        sa.CheckConstraint("char_length(chain_hash) = 64", name="chain_hash_len"),
        sa.CheckConstraint("octet_length(signature) = 64", name="signature_len"),
        sa.UniqueConstraint("case_id", "seq", name="uq_chain_receipts_case_id_seq"),
    )
    op.create_index("ix_chain_receipts_case_id", "chain_receipts", ["case_id"])
    op.create_index("ix_chain_receipts_user_id", "chain_receipts", ["user_id"])

    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON cases, evidence_items, chain_receipts TO {APP}")


def downgrade() -> None:
    op.drop_table("chain_receipts")
    op.drop_table("evidence_items")
    op.drop_table("cases")

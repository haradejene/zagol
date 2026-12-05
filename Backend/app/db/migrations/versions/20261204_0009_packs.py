"""S6: evidence packs (signed manifests, verification codes, PDF hash).

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-04
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "packs",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column("code", sa.String(32), nullable=False),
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
        sa.Column("manifest_json", pg.JSONB, nullable=False),
        sa.Column("manifest_sig", sa.LargeBinary, nullable=False),
        sa.Column("key_id", sa.String(32), nullable=False),
        sa.Column("pdf_sha256", sa.String(64)),
        sa.Column(
            "issued_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")
        ),
        sa.Column("rendered_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("code", name="uq_packs_code"),
    )
    op.create_index("ix_packs_case_id", "packs", ["case_id"])
    op.create_index("ix_packs_user_id", "packs", ["user_id"])
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON packs TO zagol_app")


def downgrade() -> None:
    op.drop_table("packs")

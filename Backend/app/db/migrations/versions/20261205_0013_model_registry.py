"""AI model artifact registry (AI_SPEC section 20).

Revision ID: 0013
Revises: 0012
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "model_registry",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("version", sa.String(128), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("signature", sa.Text, nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("active", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.UniqueConstraint("name", "version", name="uq_model_registry_name_version"),
        sa.CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name="ck_model_registry_sha256_format"),
        sa.CheckConstraint("length(signature) > 0", name="ck_model_registry_signature_nonempty"),
    )
    op.create_index("ix_model_registry_name_active", "model_registry", ["name", "active"])
    op.execute("GRANT SELECT, INSERT ON model_registry TO zagol_app")


def downgrade() -> None:
    op.drop_table("model_registry")

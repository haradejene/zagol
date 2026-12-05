"""Object storage in PostgreSQL for deployments without an S3 bucket (STORAGE_BACKEND=postgres).

Holds the same blobs object storage would: vault ciphertext and encrypted ID images. Created on
every deployment so switching backends needs no migration; it stays empty when S3 is used.

Revision ID: 0015
Revises: 0014
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "object_store",
        sa.Column("bucket", sa.String(128), primary_key=True),
        sa.Column("key", sa.String(1024), primary_key=True),
        sa.Column("body", sa.LargeBinary(), nullable=False),
        sa.Column("content_type", sa.String(128)),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column(
            "last_modified",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON object_store TO zagol_app")


def downgrade() -> None:
    op.drop_table("object_store")

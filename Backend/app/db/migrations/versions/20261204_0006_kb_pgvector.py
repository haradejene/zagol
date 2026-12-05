"""S14: assistant knowledge base (kb_documents, kb_chunks with a pgvector HNSW cosine index).

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-04
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql as pg

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DIM = 384


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.create_table(
        "kb_documents",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("language", sa.String(16), nullable=False),
        sa.Column("source", sa.Text, nullable=False),
        sa.Column("last_updated", sa.Date, nullable=False),
        sa.Column("audience", sa.String(32), nullable=False),
        sa.Column("verified_by", sa.String(255)),
        sa.Column("needs_native_review", sa.Boolean, nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column(
            "ingested_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    op.create_table(
        "kb_chunks",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "doc_id",
            sa.String(64),
            sa.ForeignKey("kb_documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("ord", sa.Integer, nullable=False),
        sa.Column("text", sa.Text, nullable=False),
        sa.Column("embed_model", sa.String(128), nullable=False),
        sa.Column("embedding", Vector(DIM), nullable=False),
        sa.UniqueConstraint("doc_id", "ord", "embed_model", name="uq_kb_chunks_doc_ord_model"),
    )
    op.create_index("ix_kb_chunks_doc_id", "kb_chunks", ["doc_id"])
    op.execute(
        "CREATE INDEX ix_kb_chunks_embedding_hnsw ON kb_chunks "
        "USING hnsw (embedding vector_cosine_ops)"
    )
    for tbl in ("kb_documents", "kb_chunks"):
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {tbl} TO zagol_app")


def downgrade() -> None:
    op.drop_table("kb_chunks")
    op.drop_table("kb_documents")

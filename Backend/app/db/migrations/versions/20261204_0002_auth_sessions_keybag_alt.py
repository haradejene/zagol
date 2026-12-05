"""S4: rotating refresh tokens + MFA marker on sessions; decoy/alt slot on key_bags.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-04
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Pre-S4 sessions cannot be rotated: drop them (dev only; no prod data exists yet).
    op.execute("DELETE FROM sessions")
    op.add_column("sessions", sa.Column("refresh_hash", sa.LargeBinary, nullable=False))
    op.add_column("sessions", sa.Column("prev_refresh_hash", sa.LargeBinary))
    op.add_column(
        "sessions", sa.Column("access_expires_at", sa.DateTime(timezone=True), nullable=False)
    )
    op.add_column("sessions", sa.Column("mfa_verified_at", sa.DateTime(timezone=True)))
    op.create_unique_constraint("uq_sessions_refresh_hash", "sessions", ["refresh_hash"])
    op.create_check_constraint(
        "ck_sessions_refresh_hash_len", "sessions", "octet_length(refresh_hash) = 32"
    )
    op.create_index("ix_sessions_prev_refresh_hash", "sessions", ["prev_refresh_hash"])

    op.execute("DELETE FROM key_bags")
    op.add_column("key_bags", sa.Column("alt_public_key", sa.LargeBinary, nullable=False))
    op.add_column("key_bags", sa.Column("alt_wrapped_private_key", sa.LargeBinary, nullable=False))
    op.add_column("key_bags", sa.Column("alt_kdf_params", pg.JSONB, nullable=False))
    op.create_check_constraint(
        "ck_key_bags_alt_public_key_len", "key_bags", "octet_length(alt_public_key) = 32"
    )


def downgrade() -> None:
    op.drop_constraint("ck_key_bags_alt_public_key_len", "key_bags", type_="check")
    for col in ("alt_kdf_params", "alt_wrapped_private_key", "alt_public_key"):
        op.drop_column("key_bags", col)
    op.drop_index("ix_sessions_prev_refresh_hash", "sessions")
    op.drop_constraint("ck_sessions_refresh_hash_len", "sessions", type_="check")
    op.drop_constraint("uq_sessions_refresh_hash", "sessions", type_="unique")
    for col in ("mfa_verified_at", "access_expires_at", "prev_refresh_hash", "refresh_hash"):
        op.drop_column("sessions", col)

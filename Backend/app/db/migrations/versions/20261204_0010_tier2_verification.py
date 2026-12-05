"""S19: Tier 2 verification (partner_qr_tokens, verification_records, verification_vouches).

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-04
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = (
    "partner_qr_tokens",
    "verification_records",
    "verification_vouches",
)


def _ts(name: str, *, nullable: bool = True, default: bool = False) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(
        name,
        sa.DateTime(timezone=True),
        nullable=nullable,
        server_default=sa.text("now()") if default else None,
    )


def _id() -> sa.Column:  # type: ignore[type-arg]
    return sa.Column("id", pg.UUID(as_uuid=True), primary_key=True)


def _fk(
    name: str, table: str, *, ondelete: str = "CASCADE", nullable: bool = False
) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(
        name,
        pg.UUID(as_uuid=True),
        sa.ForeignKey(f"{table}.id", ondelete=ondelete),
        nullable=nullable,
    )


def upgrade() -> None:
    op.create_table(
        "partner_qr_tokens",
        _id(),
        _fk("org_id", "organizations"),
        _fk("created_by_user_id", "users", ondelete="SET NULL", nullable=True),
        sa.Column("token_hash", sa.LargeBinary, nullable=False),
        sa.Column("pathway", sa.String(24), nullable=False, server_default="standard"),
        _ts("expires_at", nullable=False),
        _fk("redeemed_by_user_id", "users", ondelete="SET NULL", nullable=True),
        _ts("redeemed_at"),
        _ts("revoked_at"),
        _ts("created_at", nullable=False, default=True),
        sa.CheckConstraint(
            "pathway IN ('standard', 'guardian_minor')", name="ck_partner_qr_tokens_pathway"
        ),
        sa.CheckConstraint(
            "octet_length(token_hash) = 32", name="ck_partner_qr_tokens_token_hash_len"
        ),
        sa.UniqueConstraint("token_hash", name="uq_partner_qr_tokens_token_hash"),
    )
    op.create_index("ix_partner_qr_tokens_org_id", "partner_qr_tokens", ["org_id"])
    op.create_index("ix_partner_qr_tokens_expires_at", "partner_qr_tokens", ["expires_at"])

    op.create_table(
        "verification_records",
        _id(),
        _fk("user_id", "users"),
        sa.Column("route", sa.String(16), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("pathway", sa.String(24)),
        _fk("org_id", "organizations", ondelete="SET NULL", nullable=True),
        sa.Column("provider", sa.String(32)),
        sa.Column("simulated", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.Column("vouch_code_hash", sa.LargeBinary),
        sa.Column("liveness_challenge", sa.String(32)),
        sa.Column("liveness_passed", sa.Boolean),
        sa.Column("sex_field", sa.String(16)),
        sa.Column("ocr_fields", pg.JSONB),
        sa.Column("match_score", sa.Float),
        sa.Column("id_image_key", sa.String(255)),
        sa.Column("selfie_image_key", sa.String(255)),
        _ts("images_expires_at"),
        _ts("images_deleted_at"),
        sa.Column("reason_code", sa.String(64)),
        sa.Column("retry_guidance_key", sa.String(64)),
        _fk("reviewer_id", "users", ondelete="SET NULL", nullable=True),
        _ts("expires_at"),
        _ts("created_at", nullable=False, default=True),
        _ts("decided_at"),
        sa.CheckConstraint(
            "route IN ('partner_qr', 'vouch', 'id_liveness')",
            name="ck_verification_records_route",
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'in_review', 'approved', 'rejected', 'expired', 'revoked')",
            name="ck_verification_records_status",
        ),
        sa.CheckConstraint(
            "pathway IS NULL OR pathway IN ('standard', 'guardian_minor')",
            name="ck_verification_records_pathway",
        ),
        sa.CheckConstraint(
            "match_score IS NULL OR (match_score >= 0.0 AND match_score <= 1.0)",
            name="ck_verification_records_match_score_range",
        ),
        sa.CheckConstraint(
            "vouch_code_hash IS NULL OR octet_length(vouch_code_hash) = 32",
            name="ck_verification_records_vouch_code_hash_len",
        ),
        sa.UniqueConstraint("vouch_code_hash", name="uq_verification_records_vouch_code_hash"),
    )
    op.create_index("ix_verification_records_user_id", "verification_records", ["user_id"])
    op.create_index(
        "ix_verification_records_status_created",
        "verification_records",
        ["status", "created_at"],
    )
    op.create_index(
        "ix_verification_records_images_expires",
        "verification_records",
        ["images_expires_at"],
    )

    op.create_table(
        "verification_vouches",
        _id(),
        _fk("verification_id", "verification_records"),
        _fk("subject_user_id", "users"),
        _fk("voucher_user_id", "users", ondelete="SET NULL", nullable=True),
        _ts("created_at", nullable=False, default=True),
        sa.CheckConstraint(
            "subject_user_id <> voucher_user_id", name="ck_verification_vouches_no_self_vouch"
        ),
        sa.UniqueConstraint(
            "verification_id",
            "voucher_user_id",
            name="uq_verification_vouches_record_voucher",
        ),
    )
    op.create_index(
        "ix_verification_vouches_subject_user_id", "verification_vouches", ["subject_user_id"]
    )

    for tbl in TABLES:
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {tbl} TO zagol_app")


def downgrade() -> None:
    for tbl in reversed(TABLES):
        op.drop_table(tbl)

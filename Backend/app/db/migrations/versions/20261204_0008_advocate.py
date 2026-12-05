"""S13: advocate pipeline (organizations, members, MFA, subscriptions, sharing, threads, notes).

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-04
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = (
    "organizations",
    "org_members",
    "admin_mfa",
    "super_admins",
    "subscriptions",
    "shared_cases",
    "shared_items",
    "shared_payloads",
    "case_messages",
    "case_notes",
    "referrals",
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


def _user_pk() -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(
        "user_id",
        pg.UUID(as_uuid=True),
        sa.ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )


def _codes(name: str) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(
        name, pg.ARRAY(sa.String(48)), nullable=False, server_default=sa.text("'{}'")
    )


def upgrade() -> None:
    op.create_table(
        "organizations",
        _id(),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="active"),
        _ts("created_at", nullable=False, default=True),
        sa.CheckConstraint(
            "status IN ('active', 'suspended')", name="ck_organizations_status"
        ),
    )

    op.create_table(
        "org_members",
        _id(),
        _fk("org_id", "organizations"),
        _fk("user_id", "users"),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("public_key", sa.LargeBinary),
        _ts("created_at", nullable=False, default=True),
        sa.CheckConstraint("role IN ('advocate', 'manager')", name="ck_org_members_role"),
        sa.CheckConstraint(
            "public_key IS NULL OR octet_length(public_key) = 32",
            name="ck_org_members_public_key_len",
        ),
        sa.UniqueConstraint("org_id", "user_id", name="uq_org_members_org_user"),
    )
    op.create_index("ix_org_members_user_id", "org_members", ["user_id"])

    op.create_table(
        "admin_mfa",
        _user_pk(),
        sa.Column("totp_secret_ct", sa.LargeBinary, nullable=False),
        _ts("confirmed_at"),
        sa.Column("last_counter", sa.Integer),
        _ts("created_at", nullable=False, default=True),
    )

    op.create_table(
        "super_admins",
        _user_pk(),
        _ts("created_at", nullable=False, default=True),
    )

    op.create_table(
        "subscriptions",
        _id(),
        _fk("org_id", "organizations"),
        sa.Column("plan", sa.String(16), nullable=False, server_default="free"),
        sa.Column("status", sa.String(16), nullable=False, server_default="active"),
        _ts("period_start", nullable=False),
        _ts("period_end"),
        _ts("updated_at", nullable=False, default=True),
        sa.CheckConstraint(
            "plan IN ('free', 'pro', 'insights', 'enterprise')", name="ck_subscriptions_plan"
        ),
        sa.CheckConstraint(
            "status IN ('active', 'suspended')", name="ck_subscriptions_status"
        ),
        sa.UniqueConstraint("org_id", name="uq_subscriptions_org_id"),
    )

    op.create_table(
        "shared_cases",
        _id(),
        _fk("user_id", "users"),
        _fk("case_id", "cases"),
        _fk("org_id", "organizations"),
        sa.Column("share_mode", sa.String(16), nullable=False),
        sa.Column("case_code", sa.String(16), nullable=False),
        sa.Column("owner_ref", sa.LargeBinary, nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="draft"),
        sa.Column("allow_referral", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.Column("thread_public_key", sa.LargeBinary, nullable=False),
        sa.Column("thread_key_wrapped", sa.LargeBinary, nullable=False),
        sa.Column("severity", sa.String(16)),
        sa.Column("risk_band", sa.String(16)),
        _codes("action_ids"),
        _ts("triaged_at"),
        _ts("shared_at", nullable=False, default=True),
        _ts("status_changed_at"),
        _ts("withdrawn_at"),
        sa.CheckConstraint(
            "share_mode IN ('anonymous', 'identified')", name="ck_shared_cases_share_mode"
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'received', 'in_progress', 'referred', 'resolved', "
            "'withdrawn')",
            name="ck_shared_cases_status",
        ),
        sa.CheckConstraint(
            "octet_length(thread_public_key) = 32", name="ck_shared_cases_thread_pk_len"
        ),
        sa.UniqueConstraint("case_code", name="uq_shared_cases_case_code"),
    )
    op.create_index("ix_shared_cases_org_status", "shared_cases", ["org_id", "status"])
    op.create_index("ix_shared_cases_user_id", "shared_cases", ["user_id"])

    op.create_table(
        "shared_items",
        _id(),
        _fk("shared_case_id", "shared_cases"),
        sa.Column("kind", sa.String(16), nullable=False, server_default="evidence"),
        sa.Column("ciphertext_ref", sa.String(255)),
        sa.Column("size_bytes", sa.Integer, nullable=False),
        sa.Column("mime", sa.String(128), nullable=False),
        _ts("captured_at"),
        sa.Column("category", sa.String(32)),
        sa.Column("severity", sa.String(16)),
        _codes("reason_codes"),
        sa.Column("item_hash", sa.String(64)),
        _ts("created_at", nullable=False, default=True),
        sa.CheckConstraint(
            "kind IN ('evidence', 'note', 'identity')", name="ck_shared_items_kind"
        ),
    )
    op.create_index("ix_shared_items_shared_case_id", "shared_items", ["shared_case_id"])

    op.create_table(
        "shared_payloads",
        _id(),
        _fk("shared_case_id", "shared_cases"),
        _fk("shared_item_id", "shared_items"),
        _fk("member_id", "org_members"),
        sa.Column("wrapped_item_key", sa.LargeBinary, nullable=False),
        sa.UniqueConstraint(
            "shared_item_id", "member_id", name="uq_shared_payloads_item_member"
        ),
    )
    op.create_index("ix_shared_payloads_member_id", "shared_payloads", ["member_id"])

    op.create_table(
        "case_messages",
        _id(),
        _fk("shared_case_id", "shared_cases"),
        sa.Column("sender", sa.String(16), nullable=False),
        _fk("sender_member_id", "org_members", ondelete="SET NULL", nullable=True),
        sa.Column("body_ct", sa.LargeBinary, nullable=False),
        sa.Column("wrapped_keys", pg.JSONB, nullable=False),
        _ts("sent_at", nullable=False, default=True),
        sa.CheckConstraint(
            "sender IN ('survivor', 'advocate')", name="ck_case_messages_sender"
        ),
    )
    op.create_index(
        "ix_case_messages_case_sent", "case_messages", ["shared_case_id", "sent_at"]
    )

    op.create_table(
        "case_notes",
        _id(),
        _fk("shared_case_id", "shared_cases"),
        _fk("author_member_id", "org_members", ondelete="SET NULL", nullable=True),
        sa.Column("body_ct", sa.LargeBinary, nullable=False),
        sa.Column("wrapped_keys", pg.JSONB, nullable=False),
        _ts("created_at", nullable=False, default=True),
    )
    op.create_index("ix_case_notes_shared_case_id", "case_notes", ["shared_case_id"])

    op.create_table(
        "referrals",
        _id(),
        _fk("shared_case_id", "shared_cases"),
        sa.Column("referral_id", sa.String(64), nullable=False),
        _fk("referred_by", "org_members", ondelete="SET NULL", nullable=True),
        _ts("referred_at", nullable=False, default=True),
    )
    op.create_index("ix_referrals_shared_case_id", "referrals", ["shared_case_id"])

    # Org-scoped audit queries filter on meta->>'org_id'.
    op.create_index(
        "ix_audit_logs_org_id",
        "audit_logs",
        [sa.text("(meta->>'org_id')"), sa.text("at DESC")],
    )

    for tbl in TABLES:
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {tbl} TO zagol_app")


def downgrade() -> None:
    op.drop_index("ix_audit_logs_org_id", table_name="audit_logs")
    for tbl in reversed(TABLES):
        op.drop_table(tbl)

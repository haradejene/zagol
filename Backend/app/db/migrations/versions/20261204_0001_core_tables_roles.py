"""S3 core tables, pgvector, least-privilege roles and audit_logs protection.

Revision ID: 0001
Revises:
Create Date: 2026-12-04

Roles are cluster-wide, so creation is idempotent and the downgrade drops them only when no
other database still depends on them.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP, ANALYTICS, MAINT = "zagol_app", "zagol_analytics", "zagol_maintenance"
AUDIT_RETENTION = "12 months"  # SRS 8.2
APP_RW_TABLES = ("users", "auth_identities", "sessions", "consents", "key_bags")


def _ts(name: str, nullable: bool = False, default: bool = True) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(
        name,
        sa.DateTime(timezone=True),
        nullable=nullable,
        server_default=sa.text("now()") if default else None,
    )


def _user_fk() -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(
        "user_id",
        pg.UUID(as_uuid=True),
        sa.ForeignKey("users.id", ondelete="CASCADE", name=None),
        nullable=False,
    )


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.create_table(
        "users",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column("pseudonym", sa.String(64), nullable=False),
        sa.Column("tier", sa.SmallInteger, nullable=False, server_default=sa.text("1")),
        sa.Column("language", sa.String(8), nullable=False, server_default="en"),
        sa.Column("trust_level", sa.SmallInteger, nullable=False, server_default=sa.text("0")),
        sa.Column("status", sa.String(16), nullable=False, server_default="active"),
        _ts("created_at"),
        _ts("updated_at"),
        sa.CheckConstraint("tier BETWEEN 0 AND 2", name="tier"),
        sa.CheckConstraint("trust_level BETWEEN 0 AND 100", name="trust_level"),
        sa.CheckConstraint("language IN ('am', 'om', 'en', 'ti')", name="language"),
        sa.CheckConstraint("status IN ('active', 'locked', 'suspended')", name="status"),
    )
    op.create_index("ix_users_pseudonym", "users", ["pseudonym"])

    op.create_table(
        "auth_identities",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        _user_fk(),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("identifier_hash", sa.LargeBinary, nullable=False),
        sa.Column("identifier_ct", sa.LargeBinary),
        sa.Column("secret_hash", sa.String(255)),
        _ts("verified_at", nullable=True, default=False),
        _ts("created_at"),
        sa.CheckConstraint("kind IN ('telegram', 'phone', 'code')", name="kind"),
        sa.CheckConstraint("octet_length(identifier_hash) = 32", name="identifier_hash_len"),
        sa.CheckConstraint("kind <> 'code' OR secret_hash IS NOT NULL", name="code_has_secret"),
        sa.UniqueConstraint(
            "kind", "identifier_hash", name="uq_auth_identities_kind_identifier"
        ),
    )
    op.create_index("ix_auth_identities_user_id", "auth_identities", ["user_id"])

    op.create_table(
        "sessions",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        _user_fk(),
        sa.Column("token_hash", sa.LargeBinary, nullable=False),
        sa.Column("device_label", sa.String(64)),
        _ts("created_at"),
        _ts("last_seen_at"),
        _ts("expires_at", default=False),
        _ts("revoked_at", nullable=True, default=False),
        sa.CheckConstraint("octet_length(token_hash) = 32", name="token_hash_len"),
        sa.CheckConstraint("expires_at > created_at", name="expiry_after_creation"),
        sa.UniqueConstraint("token_hash", name="uq_sessions_token_hash"),
    )
    op.create_index("ix_sessions_user_id", "sessions", ["user_id"])
    op.create_index("ix_sessions_expires_at", "sessions", ["expires_at"])

    op.create_table(
        "consents",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        _user_fk(),
        sa.Column("purpose", sa.String(40), nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        _ts("created_at"),
        _ts("revoked_at", nullable=True, default=False),
        sa.CheckConstraint("state IN ('granted', 'revoked')", name="state"),
        sa.CheckConstraint("purpose ~ '^[a-z][a-z0-9_]{1,39}$'", name="purpose_format"),
        sa.CheckConstraint(
            "(state = 'revoked') = (revoked_at IS NOT NULL)", name="revoked_at_set"
        ),
    )
    op.create_index("ix_consents_user_id_purpose", "consents", ["user_id", "purpose"])

    op.create_table(
        "key_bags",
        sa.Column(
            "user_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("public_key", sa.LargeBinary, nullable=False),
        sa.Column("wrapped_private_key", sa.LargeBinary, nullable=False),
        sa.Column("kdf_params", pg.JSONB, nullable=False),
        sa.Column("recovery_wrapped_private_key", sa.LargeBinary),
        sa.Column("version", sa.Integer, nullable=False, server_default=sa.text("1")),
        _ts("created_at"),
        _ts("updated_at"),
        sa.CheckConstraint("octet_length(public_key) = 32", name="public_key_len"),
        sa.CheckConstraint("version >= 1", name="version_positive"),
    )

    op.create_table(
        "audit_logs",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column("actor_kind", sa.String(16), nullable=False),
        sa.Column("actor_id", pg.UUID(as_uuid=True)),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("target_kind", sa.String(32)),
        sa.Column("target_id", pg.UUID(as_uuid=True)),
        _ts("at"),
        sa.Column("meta", pg.JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.CheckConstraint(
            "actor_kind IN ('user', 'advocate', 'admin', 'superadmin', 'system')",
            name="actor_kind",
        ),
        sa.CheckConstraint("action ~ '^[a-z][a-z0-9_.]{1,63}$'", name="action_format"),
    )
    op.create_index("ix_audit_logs_at", "audit_logs", ["at"])
    op.create_index("ix_audit_logs_actor", "audit_logs", ["actor_kind", "actor_id"])

    # ---------------------------------------------------------------- roles and grants
    for role in (APP, ANALYTICS, MAINT):
        op.execute(
            f"DO $$ BEGIN IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '{role}') "  # nosec B608: constant identifiers
            f"THEN CREATE ROLE {role} NOLOGIN; END IF; END $$"
        )
        # Lets the migrating owner (e.g. a non-superuser cloud owner) SET ROLE to it.
        op.execute(f"GRANT {role} TO CURRENT_USER")
        op.execute(f"GRANT USAGE ON SCHEMA public TO {role}")

    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {', '.join(APP_RW_TABLES)} TO {APP}")
    op.execute(f"GRANT SELECT, INSERT ON audit_logs TO {APP}")  # append-only for the app
    op.execute(f"GRANT SELECT, DELETE ON audit_logs TO {MAINT}")  # age-based purge only (RLS)
    # ANALYTICS gets SELECT on insight_events only, granted by the S15 migration that creates it.

    # Row-level security: the table owner (migrations) bypasses it; the roles do not.
    op.execute("ALTER TABLE audit_logs ENABLE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY audit_app_insert ON audit_logs FOR INSERT TO {APP} WITH CHECK (true)")
    op.execute(f"CREATE POLICY audit_app_select ON audit_logs FOR SELECT TO {APP} USING (true)")
    op.execute(f"CREATE POLICY audit_maint_select ON audit_logs FOR SELECT TO {MAINT} USING (true)")
    op.execute(
        f"CREATE POLICY audit_maint_purge ON audit_logs FOR DELETE TO {MAINT} "
        f"USING (at < now() - interval '{AUDIT_RETENTION}')"
    )


def downgrade() -> None:
    for table in ("audit_logs", "key_bags", "consents", "sessions", "auth_identities", "users"):
        op.drop_table(table)  # policies, indexes and grants go with the tables
    for role in (APP, ANALYTICS, MAINT):
        op.execute(f"REVOKE USAGE ON SCHEMA public FROM {role}")
        # Other databases in the cluster may still use the role: drop only if nothing depends on it.
        op.execute(
            f"DO $$ BEGIN DROP ROLE IF EXISTS {role}; "
            f"EXCEPTION WHEN dependent_objects_still_exist THEN NULL; END $$"
        )
    op.execute("DROP EXTENSION IF EXISTS vector")

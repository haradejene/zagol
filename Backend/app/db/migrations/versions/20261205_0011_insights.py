"""S15 Impunity Map: org-scoped, anonymous insight contributions.

Revision ID: 0011
Revises: 0010
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "cases",
        sa.Column(
            "insight_contributed", sa.Boolean, nullable=False, server_default=sa.text("false")
        ),
    )
    op.create_table(
        "insight_events",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "org_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("abuse_type", sa.String(32), nullable=False),
        sa.Column("severity", sa.String(16), nullable=False),
        sa.Column("platform", sa.String(16), nullable=False),
        sa.Column("region_coarse", sa.String(32), nullable=False),
        sa.Column("week", sa.Date, nullable=False),
        sa.Column("language", sa.String(8), nullable=False),
        sa.Column("synthetic", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "abuse_type IN ('sextortion', 'threat', 'harassment', 'doxxing_threat', "
            "'stalking', 'impersonation', 'other')",
            name="ck_insight_events_abuse_type",
        ),
        sa.CheckConstraint(
            "severity IN ('low', 'medium', 'high', 'critical')",
            name="ck_insight_events_severity",
        ),
        sa.CheckConstraint(
            "platform IN ('facebook', 'instagram', 'tiktok', 'telegram', 'whatsapp', "
            "'x', 'youtube', 'other')",
            name="ck_insight_events_platform",
        ),
        sa.CheckConstraint(
            "region_coarse IN ('addis_ababa', 'afar', 'amhara', 'benishangul_gumuz', "
            "'central_ethiopia', 'dire_dawa', 'gambela', 'harari', 'oromia', 'sidama', "
            "'somali', 'south_ethiopia', 'southwest_ethiopia', 'tigray', 'other')",
            name="ck_insight_events_region_coarse",
        ),
        sa.CheckConstraint(
            "language IN ('am', 'om', 'en', 'ti')", name="ck_insight_events_language"
        ),
        sa.CheckConstraint("EXTRACT(ISODOW FROM week) = 1", name="ck_insight_events_week_monday"),
    )
    op.create_index("ix_insight_events_org_week", "insight_events", ["org_id", "week"])

    op.execute("GRANT INSERT ON insight_events TO zagol_app")
    op.execute("GRANT SELECT ON insight_events TO zagol_analytics")
    op.execute("ALTER TABLE insight_events ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE insight_events FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY insight_events_app_insert ON insight_events "
        "FOR INSERT TO zagol_app WITH CHECK (true)"
    )
    op.execute(
        "CREATE POLICY insight_events_analytics_select ON insight_events "
        "FOR SELECT TO zagol_analytics USING "
        "(org_id::text = current_setting('app.insights_org_id', true))"
    )


def downgrade() -> None:
    op.drop_table("insight_events")
    op.drop_column("cases", "insight_contributed")

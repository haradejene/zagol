"""S12: Trusted Circle (trusted_contacts, takeover_items, alerts).

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-04
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _ts(name: str, *, nullable: bool = True, default: bool = False) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(
        name,
        sa.DateTime(timezone=True),
        nullable=nullable,
        server_default=sa.text("now()") if default else None,
    )


def _user(name: str = "user_id") -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(
        name, pg.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )


def upgrade() -> None:
    op.create_table(
        "trusted_contacts",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        _user(),
        sa.Column("channel", sa.String(16), nullable=False),
        sa.Column("state", sa.String(16), nullable=False, server_default="invited"),
        sa.Column("invite_hash", sa.LargeBinary, unique=True),
        _ts("invite_expires_at"),
        sa.Column("contact_hash", sa.LargeBinary),
        sa.Column("contact_ct", sa.LargeBinary),
        sa.Column("alias_ct", sa.LargeBinary),
        sa.Column("label_ct", sa.LargeBinary),
        sa.Column(
            "contact_user_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
        ),
        sa.Column("contact_public_key", sa.LargeBinary),
        _ts("created_at", nullable=False, default=True),
        _ts("accepted_at"),
        _ts("revoked_at"),
        sa.CheckConstraint(
            "channel IN ('telegram', 'phone')", name="ck_trusted_contacts_channel"
        ),
        sa.CheckConstraint(
            "state IN ('invited', 'accepted', 'revoked')", name="ck_trusted_contacts_state"
        ),
        sa.CheckConstraint(
            "contact_public_key IS NULL OR octet_length(contact_public_key) = 32",
            name="ck_trusted_contacts_public_key_len",
        ),
    )
    op.create_index("ix_trusted_contacts_user_id", "trusted_contacts", ["user_id"])
    op.create_index(
        "ix_trusted_contacts_contact_user_id", "trusted_contacts", ["contact_user_id"]
    )

    op.create_table(
        "takeover_items",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "contact_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("trusted_contacts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        _user(),
        sa.Column(
            "item_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("evidence_items.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("wrapped_item_key", sa.LargeBinary, nullable=False),
        _ts("created_at", nullable=False, default=True),
        sa.UniqueConstraint("contact_id", "item_id", name="uq_takeover_items_contact_item"),
    )
    op.create_index("ix_takeover_items_user_id", "takeover_items", ["user_id"])

    op.create_table(
        "alerts",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        _user(),
        sa.Column("kind", sa.String(16), nullable=False),
        _ts("sent_at", nullable=False, default=True),
        _ts("delivered_at"),
        sa.Column("recipients", sa.Integer, nullable=False, server_default="0"),
        sa.Column("delivered", sa.Integer, nullable=False, server_default="0"),
        sa.Column("failed", sa.Integer, nullable=False, server_default="0"),
        sa.CheckConstraint("kind IN ('help', 'duress', 'danger')", name="ck_alerts_kind"),
    )
    op.create_index("ix_alerts_user_id", "alerts", ["user_id"])
    op.create_index("ix_alerts_sent_at", "alerts", ["sent_at"])

    for tbl in ("trusted_contacts", "takeover_items", "alerts"):
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {tbl} TO zagol_app")


def downgrade() -> None:
    op.drop_table("alerts")
    op.drop_table("takeover_items")
    op.drop_table("trusted_contacts")

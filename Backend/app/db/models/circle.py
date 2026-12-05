"""Trusted Circle tables (ARCHITECTURE 4, SRS 4.11): trusted_contacts, takeover_items, alerts.

- Delivery addresses (Telegram chat id, phone) and her alias are server-encrypted (`*_ct`) because
  the server must deliver alerts; lookups use HMAC hashes. Nothing here holds abuse content.
- `takeover_items` holds item keys re-wrapped by HER client to the contact's public key; the
  ciphertext blob stays where it is. A contact reads only items listed here (FR-CIR-3).
- `alerts` rows carry kind and counts only, never text or location, and are purged after 30 days.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.models._common import created_at, uuid_pk
from app.db.models.auth import user_fk

CONTACT_CHANNELS = ("telegram", "phone")
CONTACT_STATES = ("invited", "accepted", "revoked")
ALERT_KINDS = ("help", "duress", "danger")


class TrustedContact(Base):
    __tablename__ = "trusted_contacts"

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = user_fk()
    channel: Mapped[str] = mapped_column(String(16), nullable=False)
    state: Mapped[str] = mapped_column(String(16), nullable=False, server_default="invited")
    invite_hash: Mapped[bytes | None] = mapped_column(LargeBinary, unique=True)
    invite_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    contact_hash: Mapped[bytes | None] = mapped_column(LargeBinary)
    contact_ct: Mapped[bytes | None] = mapped_column(LargeBinary)
    alias_ct: Mapped[bytes | None] = mapped_column(LargeBinary)  # her alias, shown in alerts
    label_ct: Mapped[bytes | None] = mapped_column(LargeBinary)  # client-encrypted, her eyes only
    contact_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    contact_public_key: Mapped[bytes | None] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = created_at()
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint(f"channel IN {CONTACT_CHANNELS}", name="channel"),
        CheckConstraint(f"state IN {CONTACT_STATES}", name="state"),
        CheckConstraint(
            "contact_public_key IS NULL OR octet_length(contact_public_key) = 32",
            name="public_key_len",
        ),
        Index("ix_trusted_contacts_user_id", "user_id"),
        Index("ix_trusted_contacts_contact_user_id", "contact_user_id"),
    )


class TakeoverItem(Base):
    __tablename__ = "takeover_items"

    id: Mapped[uuid.UUID] = uuid_pk()
    contact_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("trusted_contacts.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = user_fk()
    item_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("evidence_items.id", ondelete="CASCADE"), nullable=False
    )
    wrapped_item_key: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    created_at: Mapped[datetime] = created_at()

    __table_args__ = (
        UniqueConstraint("contact_id", "item_id", name="uq_takeover_items_contact_item"),
        Index("ix_takeover_items_user_id", "user_id"),
    )


class Alert(Base):
    __tablename__ = "alerts"

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = user_fk()
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    sent_at: Mapped[datetime] = created_at()
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    recipients: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    delivered: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    failed: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")

    __table_args__ = (
        CheckConstraint(f"kind IN {ALERT_KINDS}", name="kind"),
        Index("ix_alerts_user_id", "user_id"),
        Index("ix_alerts_sent_at", "sent_at"),
    )

"""Advocate pipeline tables (ARCHITECTURE section 4, SRS 4.12, 4.16; plan 000 G6).

- `organizations`, `org_members` (X25519 public key per member), `subscriptions`.
- `admin_mfa` holds one server-sealed TOTP secret per admin user (members and super admins), so a
  person in several orgs enrols once. `super_admins` lists platform operators.
- `shared_cases`: one per (her case, org). `user_id`/`case_id` are server-side only and never leave
  in an admin response; `owner_ref` is an org-scoped HMAC. Triage stores only severity, risk band,
  action ids and time (G6).
- `shared_items` are her items RE-ENCRYPTED by her client for the org (fresh key, AAD without her
  ids); `shared_payloads` wrap each item key to each member. Withdraw deletes items, payloads,
  messages and notes.
- `case_messages` and `case_notes` hold client ciphertext plus per-recipient wrapped keys.
- A share starts as `draft` (metadata + wrapped keys), blobs are uploaded, then `submit` makes it
  `received`. Admins never see drafts or withdrawn cases. The referral directory is a reviewed file
  (`data/advocate/referrals.yaml`); `referrals` stores only its ids.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.models._common import created_at, updated_at, uuid_pk
from app.db.models.auth import user_fk

ORG_STATUSES = ("active", "suspended")
MEMBER_ROLES = ("advocate", "manager")
PLANS = ("free", "pro", "insights", "enterprise")
SUB_STATUSES = ("active", "suspended")
SHARE_MODES = ("anonymous", "identified")
CASE_STATUSES = ("draft", "received", "in_progress", "referred", "resolved", "withdrawn")


def _fk(table: str, *, ondelete: str = "CASCADE", nullable: bool = False) -> Mapped[Any]:
    return mapped_column(
        UUID(as_uuid=True), ForeignKey(f"{table}.id", ondelete=ondelete), nullable=nullable
    )


class Organization(Base):
    __tablename__ = "organizations"

    id: Mapped[uuid.UUID] = uuid_pk()
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="active")
    created_at: Mapped[datetime] = created_at()

    __table_args__ = (CheckConstraint(f"status IN {ORG_STATUSES}", name="status"),)


class OrgMember(Base):
    __tablename__ = "org_members"

    id: Mapped[uuid.UUID] = uuid_pk()
    org_id: Mapped[uuid.UUID] = _fk("organizations")
    user_id: Mapped[uuid.UUID] = user_fk()
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    public_key: Mapped[bytes | None] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = created_at()

    __table_args__ = (
        CheckConstraint(f"role IN {MEMBER_ROLES}", name="role"),
        CheckConstraint(
            "public_key IS NULL OR octet_length(public_key) = 32", name="public_key_len"
        ),
        UniqueConstraint("org_id", "user_id", name="uq_org_members_org_user"),
        Index("ix_org_members_user_id", "user_id"),
    )


class AdminMfa(Base):
    __tablename__ = "admin_mfa"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    totp_secret_ct: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_counter: Mapped[int | None] = mapped_column(Integer)  # replay guard
    created_at: Mapped[datetime] = created_at()


class SuperAdmin(Base):
    __tablename__ = "super_admins"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    created_at: Mapped[datetime] = created_at()


class Subscription(Base):
    __tablename__ = "subscriptions"

    id: Mapped[uuid.UUID] = uuid_pk()
    org_id: Mapped[uuid.UUID] = _fk("organizations")
    plan: Mapped[str] = mapped_column(String(16), nullable=False, server_default="free")
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="active")
    period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    period_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = updated_at()

    __table_args__ = (
        CheckConstraint(f"plan IN {PLANS}", name="plan"),
        CheckConstraint(f"status IN {SUB_STATUSES}", name="status"),
        UniqueConstraint("org_id", name="uq_subscriptions_org_id"),
    )


class SharedCase(Base):
    __tablename__ = "shared_cases"

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = user_fk()  # server-side only; never in admin responses
    case_id: Mapped[uuid.UUID] = _fk("cases")  # server-side only
    org_id: Mapped[uuid.UUID] = _fk("organizations")
    share_mode: Mapped[str] = mapped_column(String(16), nullable=False)
    case_code: Mapped[str] = mapped_column(String(16), nullable=False, unique=True)
    owner_ref: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="draft")
    allow_referral: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    thread_public_key: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    thread_key_wrapped: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)  # to HER key
    severity: Mapped[str | None] = mapped_column(String(16))
    risk_band: Mapped[str | None] = mapped_column(String(16))
    action_ids: Mapped[list[str]] = mapped_column(
        ARRAY(String(48)), nullable=False, server_default=text("'{}'")
    )
    triaged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    shared_at: Mapped[datetime] = created_at()
    status_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint(f"share_mode IN {SHARE_MODES}", name="share_mode"),
        CheckConstraint(f"status IN {CASE_STATUSES}", name="status"),
        CheckConstraint("octet_length(thread_public_key) = 32", name="thread_pk_len"),
        Index("ix_shared_cases_org_status", "org_id", "status"),
        Index("ix_shared_cases_user_id", "user_id"),
    )


class SharedItem(Base):
    __tablename__ = "shared_items"

    id: Mapped[uuid.UUID] = uuid_pk()  # client-chosen opaque ref, bound into the item AAD
    shared_case_id: Mapped[uuid.UUID] = _fk("shared_cases")
    kind: Mapped[str] = mapped_column(String(16), nullable=False, server_default="evidence")
    ciphertext_ref: Mapped[str | None] = mapped_column(String(255))  # set when uploaded
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    mime: Mapped[str] = mapped_column(String(128), nullable=False)
    captured_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    category: Mapped[str | None] = mapped_column(String(32))
    severity: Mapped[str | None] = mapped_column(String(16))
    reason_codes: Mapped[list[str]] = mapped_column(
        ARRAY(String(48)), nullable=False, server_default=text("'{}'")
    )
    item_hash: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = created_at()

    __table_args__ = (
        CheckConstraint("kind IN ('evidence', 'note', 'identity')", name="kind"),
        Index("ix_shared_items_shared_case_id", "shared_case_id"),
    )


class SharedPayload(Base):
    __tablename__ = "shared_payloads"

    id: Mapped[uuid.UUID] = uuid_pk()
    shared_case_id: Mapped[uuid.UUID] = _fk("shared_cases")
    shared_item_id: Mapped[uuid.UUID] = _fk("shared_items")
    member_id: Mapped[uuid.UUID] = _fk("org_members")
    wrapped_item_key: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)

    __table_args__ = (
        UniqueConstraint("shared_item_id", "member_id", name="uq_shared_payloads_item_member"),
        Index("ix_shared_payloads_member_id", "member_id"),
    )


class CaseMessage(Base):
    __tablename__ = "case_messages"

    id: Mapped[uuid.UUID] = uuid_pk()
    shared_case_id: Mapped[uuid.UUID] = _fk("shared_cases")
    sender: Mapped[str] = mapped_column(String(16), nullable=False)
    sender_member_id: Mapped[uuid.UUID | None] = _fk(
        "org_members", ondelete="SET NULL", nullable=True
    )
    body_ct: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    wrapped_keys: Mapped[dict[str, str]] = mapped_column(JSONB, nullable=False)
    sent_at: Mapped[datetime] = created_at()

    __table_args__ = (
        CheckConstraint("sender IN ('survivor', 'advocate')", name="sender"),
        Index("ix_case_messages_case_sent", "shared_case_id", "sent_at"),
    )


class CaseNote(Base):
    __tablename__ = "case_notes"

    id: Mapped[uuid.UUID] = uuid_pk()
    shared_case_id: Mapped[uuid.UUID] = _fk("shared_cases")
    author_member_id: Mapped[uuid.UUID | None] = _fk(
        "org_members", ondelete="SET NULL", nullable=True
    )
    body_ct: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    wrapped_keys: Mapped[dict[str, str]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = created_at()

    __table_args__ = (Index("ix_case_notes_shared_case_id", "shared_case_id"),)


class Referral(Base):
    __tablename__ = "referrals"

    id: Mapped[uuid.UUID] = uuid_pk()
    shared_case_id: Mapped[uuid.UUID] = _fk("shared_cases")
    referral_id: Mapped[str] = mapped_column(String(64), nullable=False)  # directory file id
    referred_by: Mapped[uuid.UUID | None] = _fk("org_members", ondelete="SET NULL", nullable=True)
    referred_at: Mapped[datetime] = created_at()

    __table_args__ = (Index("ix_referrals_shared_case_id", "shared_case_id"),)

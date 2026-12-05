"""Auth tables: identities, sessions, consents, key bags. All cascade-delete with the user.

Identifiers are stored as HMAC (identifier_hash); phone numbers optionally as ciphertext.
Session tokens are stored only as hashes (plan 000 decision 3: opaque cookie sessions).
The server cannot decrypt any wrapped private key.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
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
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.models._common import created_at, updated_at, uuid_pk

IDENTITY_KINDS = ("telegram", "phone", "code")
CONSENT_STATES = ("granted", "revoked")


def user_fk() -> Mapped[uuid.UUID]:
    return mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )


class AuthIdentity(Base):
    __tablename__ = "auth_identities"

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = user_fk()
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    identifier_hash: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    identifier_ct: Mapped[bytes | None] = mapped_column(LargeBinary)
    secret_hash: Mapped[str | None] = mapped_column(String(255))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = created_at()

    __table_args__ = (
        CheckConstraint(f"kind IN {IDENTITY_KINDS}", name="kind"),
        CheckConstraint("octet_length(identifier_hash) = 32", name="identifier_hash_len"),
        CheckConstraint("kind <> 'code' OR secret_hash IS NOT NULL", name="code_has_secret"),
        UniqueConstraint("kind", "identifier_hash", name="uq_auth_identities_kind_identifier"),
        Index("ix_auth_identities_user_id", "user_id"),
    )


class Session(Base):
    __tablename__ = "sessions"

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = user_fk()
    token_hash: Mapped[bytes] = mapped_column(LargeBinary, nullable=False, unique=True)  # access
    refresh_hash: Mapped[bytes] = mapped_column(LargeBinary, nullable=False, unique=True)
    prev_refresh_hash: Mapped[bytes | None] = mapped_column(LargeBinary)  # reuse detection
    access_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    mfa_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    device_label: Mapped[str | None] = mapped_column(String(64))  # server-derived, e.g. "Android"
    created_at: Mapped[datetime] = created_at()
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint("octet_length(token_hash) = 32", name="token_hash_len"),
        CheckConstraint("octet_length(refresh_hash) = 32", name="refresh_hash_len"),
        CheckConstraint("expires_at > created_at", name="expiry_after_creation"),
        Index("ix_sessions_user_id", "user_id"),
        Index("ix_sessions_expires_at", "expires_at"),
        Index("ix_sessions_prev_refresh_hash", "prev_refresh_hash"),
    )


class Consent(Base):
    __tablename__ = "consents"

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = user_fk()
    purpose: Mapped[str] = mapped_column(String(40), nullable=False)
    state: Mapped[str] = mapped_column(String(16), nullable=False)
    created_at: Mapped[datetime] = created_at()
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint(f"state IN {CONSENT_STATES}", name="state"),
        CheckConstraint("purpose ~ '^[a-z][a-z0-9_]{1,39}$'", name="purpose_format"),
        CheckConstraint("(state = 'revoked') = (revoked_at IS NOT NULL)", name="revoked_at_set"),
        Index("ix_consents_user_id_purpose", "user_id", "purpose"),
    )


class KeyBag(Base):
    __tablename__ = "key_bags"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    public_key: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    wrapped_private_key: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    kdf_params: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    recovery_wrapped_private_key: Mapped[bytes | None] = mapped_column(LargeBinary)
    # Second slot (plan 000 G7): a decoy key bag, or client-generated filler when she has no
    # decoy. Always present, same shape, so the API cannot reveal whether a decoy exists.
    alt_public_key: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    alt_wrapped_private_key: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    alt_kdf_params: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    created_at: Mapped[datetime] = created_at()
    updated_at: Mapped[datetime] = updated_at()

    __table_args__ = (
        CheckConstraint("octet_length(public_key) = 32", name="public_key_len"),  # X25519
        CheckConstraint("octet_length(alt_public_key) = 32", name="alt_public_key_len"),
        CheckConstraint("version >= 1", name="version_positive"),
    )

"""audit_logs: append-only. No FK to users (plan 000 C3): actor ids are pseudonymous, and the
log must survive account deletion for its fixed retention period (SRS 8.2, 12 months).

DB-enforced: role `zagol_app` may INSERT and SELECT only; `zagol_maintenance` may DELETE only
rows older than the retention period (row-level security policy). `meta` never holds content.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, Index, String, func, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.models._common import uuid_pk

ACTOR_KINDS = ("user", "advocate", "admin", "superadmin", "system")
AUDIT_RETENTION = "12 months"


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[uuid.UUID] = uuid_pk()
    actor_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    target_kind: Mapped[str | None] = mapped_column(String(32))
    target_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    meta: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )

    __table_args__ = (
        CheckConstraint(f"actor_kind IN {ACTOR_KINDS}", name="actor_kind"),
        CheckConstraint("action ~ '^[a-z][a-z0-9_.]{1,63}$'", name="action_format"),
        Index("ix_audit_logs_at", "at"),
        Index("ix_audit_logs_actor", "actor_kind", "actor_id"),
        Index("ix_audit_logs_org_id", text("(meta->>'org_id')"), text("at DESC")),  # S13
    )

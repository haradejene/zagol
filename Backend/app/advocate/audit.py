"""Advocate-side audit trail (FR-ADM-2, SRS 8.2): one append-only row per sensitive action.

Every sensitive read (inbox, case view, item download, notes, thread), export, status change and
decision (triage saved, referral, AI use, membership, subscription, MFA) writes a row through
`audit()`. `meta` may hold only whitelisted keys with ids, codes, counts and flags, never content;
a value outside that shape raises (a programming error, caught by tests).
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import record
from app.db.models import AuditLog

ActorKind = Literal["user", "advocate", "admin", "superadmin", "system"]
MetaValue = str | int | bool | None

ALLOWED_META: frozenset[str] = frozenset(
    {
        "org_id", "mode", "status", "from_status", "items", "recipients", "count", "plan",
        "months", "role", "referral_id", "feature", "redacted", "lang", "severity", "risk_band",
        "actions", "filters", "outcome", "member_id", "item_id", "degraded",
        "route", "image_kind", "reason_code", "pathway", "simulated", "deleted_count", "vouches",
    }
)  # fmt: skip
_CODE = re.compile(r"^[A-Za-z0-9_.:,\-]{0,64}$")


class AuditMetaError(ValueError):
    """Raised when a caller tries to put something that is not an id/code into audit meta."""


def _check_meta(meta: dict[str, MetaValue]) -> dict[str, MetaValue]:
    for key, value in meta.items():
        if key not in ALLOWED_META:
            raise AuditMetaError(key)
        if isinstance(value, str) and not _CODE.match(value):
            raise AuditMetaError(key)
    return meta


async def audit(
    db: AsyncSession,
    *,
    actor_kind: ActorKind,
    actor_id: uuid.UUID | None,
    action: str,
    org_id: uuid.UUID | None = None,
    target_kind: str | None = None,
    target_id: uuid.UUID | None = None,
    **meta: MetaValue,
) -> None:
    payload = _check_meta(dict(meta))
    if org_id is not None:
        payload["org_id"] = str(org_id)
    await record(
        db,
        actor_kind=actor_kind,
        actor_id=actor_id,
        action=action,
        target_kind=target_kind,
        target_id=target_id,
        meta=payload,
    )


@dataclass(frozen=True, slots=True)
class AuditRow:
    id: uuid.UUID
    at: datetime
    actor_kind: str
    actor_id: uuid.UUID | None
    action: str
    target_kind: str | None
    target_id: uuid.UUID | None
    meta: dict[str, object]


async def org_audit(
    db: AsyncSession,
    org_id: uuid.UUID,
    *,
    limit: int = 100,
    before: datetime | None = None,
    action_prefix: str | None = None,
) -> Sequence[AuditRow]:
    """Rows written for one organisation, newest first (manager view)."""
    q = select(AuditLog).where(AuditLog.meta["org_id"].astext == str(org_id))
    if before is not None:
        q = q.where(AuditLog.at < before)
    if action_prefix:
        q = q.where(AuditLog.action.startswith(action_prefix, autoescape=True))
    rows = await db.scalars(q.order_by(AuditLog.at.desc()).limit(limit))
    return [
        AuditRow(r.id, r.at, r.actor_kind, r.actor_id, r.action, r.target_kind, r.target_id,
                 dict(r.meta))
        for r in rows
    ]  # fmt: skip

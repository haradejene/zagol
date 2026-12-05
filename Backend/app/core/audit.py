"""Append-only audit records (ids and codes only; `meta` never holds content). S13 extends it."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AuditLog


async def record(
    db: AsyncSession,
    *,
    actor_kind: str,
    actor_id: uuid.UUID | None,
    action: str,
    target_kind: str | None = None,
    target_id: uuid.UUID | None = None,
    meta: dict[str, Any] | None = None,
) -> None:
    await db.execute(
        insert(AuditLog).values(
            id=uuid.uuid4(),
            actor_kind=actor_kind,
            actor_id=actor_id,
            action=action,
            target_kind=target_kind,
            target_id=target_id,
            meta=meta or {},
        )
    )

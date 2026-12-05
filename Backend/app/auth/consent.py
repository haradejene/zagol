"""Consent records (FR-REG-8): grant, revoke, check, and the `require_consent` dependency.

A grant inserts a row; a revoke closes the active row. History is kept (it holds no content).
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from typing import Literal, get_args

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import DB
from app.auth.rbac import CurrentUser, Principal
from app.core.errors import ProblemError
from app.core.time import utcnow
from app.db.models import Consent

Purpose = Literal[
    "deep_check",  # Stage-2 LLM on redacted text (FR-DET)
    "ocr_fallback",  # server-side screenshot OCR
    "llm_image",  # unredactable image to an LLM (plan 000 R5)
    "telegram_ingest",  # bot forwards classified and sealed
    "insights",  # anonymous aggregate Impunity Map events
    "advocate_share",  # sharing a case with an organisation
    "id_verification",  # Tier 2 verification processing (FR-REG-8)
]
PURPOSES: tuple[str, ...] = get_args(Purpose)


async def active_purposes(db: AsyncSession, user_id: uuid.UUID) -> set[str]:
    rows = await db.execute(
        select(Consent.purpose).where(Consent.user_id == user_id, Consent.state == "granted")
    )
    return set(rows.scalars())


async def has_consent(db: AsyncSession, user_id: uuid.UUID, purpose: str) -> bool:
    return purpose in await active_purposes(db, user_id)


async def grant(db: AsyncSession, user_id: uuid.UUID, purpose: str) -> bool:
    """Returns False if already granted (idempotent)."""
    if await has_consent(db, user_id, purpose):
        return False
    db.add(Consent(user_id=user_id, purpose=purpose, state="granted"))
    await db.flush()
    return True


async def revoke(db: AsyncSession, user_id: uuid.UUID, purpose: str) -> bool:
    res = await db.execute(
        update(Consent)
        .where(Consent.user_id == user_id, Consent.purpose == purpose, Consent.state == "granted")
        .values(state="revoked", revoked_at=utcnow())
    )
    return bool(getattr(res, "rowcount", 0))


def require_consent(purpose: Purpose) -> Callable[..., Awaitable[Principal]]:
    """Route dependency: 403 `consent_required` unless she has granted `purpose`."""

    async def dependency(principal: CurrentUser, db: DB) -> Principal:
        if not await has_consent(db, principal.user_id, purpose):
            raise ProblemError(403, "consent_required", extra={"purpose": purpose})
        return principal

    return dependency

"""Code Red steps and platform takedown pack builder (AI_SPEC §18, SRS FR-RED-1..4)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final, Literal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.i18n import Lang, TemplateCatalog
from app.core.ids import new_id
from app.core.time import utcnow
from app.db.models.photo import TakedownLog

Platform = Literal["tiktok", "facebook", "instagram", "telegram", "youtube"]
PLATFORMS: Final[tuple[Platform, ...]] = ("tiktok", "facebook", "instagram", "telegram", "youtube")
LAST_VERIFIED: Final = "2026-12-04"
DEFAULT_FOLLOWUP_HOURS: Final = 72


@dataclass(frozen=True, slots=True)
class RenderedTakedownPack:
    platform: Platform
    report_category: str
    text: str
    last_verified: str
    todo_verify: bool
    language: Lang
    fallback: bool
    needs_native_review: bool


def render_codered_steps(catalog: TemplateCatalog, lang: Lang) -> tuple[list[str], bool]:
    steps: list[str] = []
    fallback = False
    for i in range(1, 6):
        r = catalog.get("codered", f"step_{i}", lang)
        steps.append(r.text)
        fallback |= r.fallback
    return steps, fallback


def render_takedown_pack(
    catalog: TemplateCatalog,
    *,
    platform: Platform,
    lang: Lang,
    urls: list[str],
    account_handles: list[str],
    date_first_seen: str,
    neutral_summary: str,
    evidence_refs: list[str],
) -> RenderedTakedownPack:
    cat_r = catalog.get("takedown", f"{platform}_category", lang)
    body_r = catalog.get(
        "takedown",
        "pack_body",
        lang,
        platform=platform,
        report_category=cat_r.text,
        urls=", ".join(urls) if urls else "none",
        account_handles=", ".join(account_handles) if account_handles else "none",
        date_first_seen=date_first_seen or "unknown",
        neutral_summary=neutral_summary or "Non-consensual or abusive content.",
        evidence_refs=", ".join(evidence_refs) if evidence_refs else "none",
        language=lang,
    )
    fallback = cat_r.fallback or body_r.fallback
    needs_review = (
        cat_r.needs_native_review or body_r.needs_native_review or (lang != "en" and fallback)
    )
    return RenderedTakedownPack(
        platform=platform,
        report_category=cat_r.text,
        text=body_r.text,
        last_verified=LAST_VERIFIED,
        todo_verify=True,
        language=lang,
        fallback=fallback,
        needs_native_review=needs_review,
    )


async def record_takedown_log(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    case_id: uuid.UUID | None,
    platform: Platform,
    followup_hours: int = DEFAULT_FOLLOWUP_HOURS,
    note_ct: bytes | None = None,
) -> tuple[TakedownLog, datetime]:
    now = utcnow()
    followup = now + timedelta(hours=followup_hours)
    row = TakedownLog(
        id=new_id(),
        user_id=user_id,
        case_id=case_id,
        platform=platform,
        followup_at=followup,
        note_ct=note_ct,
    )
    db.add(row)
    await db.flush()
    return row, followup

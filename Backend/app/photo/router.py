"""Photo Shield and Code Red endpoints (SRS 4.8, CLAUDE.md rule 10)."""

from __future__ import annotations

import base64
import binascii
import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.auth.deps import DB, SettingsDep
from app.auth.rbac import CurrentUser
from app.auth.tokens import pepper_bytes
from app.core.errors import ProblemError
from app.core.i18n import TemplateCatalog, negotiate
from app.core.logging import get_logger
from app.core.ratelimit import rate_limit
from app.photo.hashes import ALGO_HEX_LEN, HashAlgo
from app.photo.service import (
    check_hash,
    delete_hash,
    list_hashes,
    register_hash,
    set_group_blocklist,
)
from app.photo.takedown import (
    Platform,
    record_takedown_log,
    render_codered_steps,
    render_takedown_pack,
)

log = get_logger(__name__)
router = APIRouter(tags=["photo", "codered"])

STOPNCII_URL = "https://stopncii.org/"
TAKE_IT_DOWN_URL = "https://takeitdown.ncmec.org/"


def _templates(request: Request) -> TemplateCatalog:
    cat: TemplateCatalog = request.app.state.templates
    return cat


TemplatesDep = Annotated[TemplateCatalog, Depends(_templates)]


def _b64u_decode(val: str) -> bytes:
    padded = val + "=" * (-len(val) % 4)
    try:
        return base64.urlsafe_b64decode(padded)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("invalid base64url") from exc


def _minor_refusal(
    templates: TemplateCatalog, lang_str: str | None, accept_lang: str | None
) -> ProblemError:
    lang = negotiate(lang_str, accept_lang)
    guidance = templates.get("photo", "minor_refusal", lang).text
    take_it_down = templates.get("photo", "takeitdown_guidance", lang).text
    return ProblemError(
        403,
        "minors_not_processed",
        detail="Images involving minors are never processed.",
        extra={
            "guidance": guidance,
            "take_it_down_guidance": take_it_down,
            "take_it_down_url": TAKE_IT_DOWN_URL,
        },
    )


class HashRegisterIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    algo: HashAlgo = "dhash"
    hash_hex: str = Field(
        min_length=16,
        max_length=64,
        pattern=r"^[0-9a-fA-F]+$",
        description="Perceptual hash in hex (never raw image bytes).",
    )
    label_ct: str | None = Field(default=None, max_length=512)
    share_with_groups: bool = False
    under_18: bool = False
    lang: str | None = Field(default=None, max_length=16)

    @field_validator("hash_hex")
    @classmethod
    def _len_matches(cls, v: str) -> str:
        if len(v) not in (16, 64):
            raise ValueError("hash_hex must be 16 (dhash) or 64 (pdq) hex chars")
        return v.lower()


class HashOut(BaseModel):
    id: uuid.UUID
    algo: str
    hash_hex: str
    share_with_groups: bool
    created_at: datetime


class HashCheckIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    algo: HashAlgo = "dhash"
    hash_hex: str = Field(min_length=16, max_length=64, pattern=r"^[0-9a-fA-F]+$")
    threshold: int | None = Field(default=None, ge=0, le=64)
    under_18: bool = False
    lang: str | None = Field(default=None, max_length=16)


class HashMatchOut(BaseModel):
    hash_id: uuid.UUID
    algo: str
    distance: int
    similarity: float


class HashCheckOut(BaseModel):
    matched: bool
    best_similarity: float
    min_distance: int | None
    matches: list[HashMatchOut]
    honest_limits: str
    stopncii_guidance: str
    stopncii_url: str


class GroupBlocklistIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    telegram_chat_id: int
    enabled: bool = True


class GroupBlocklistOut(BaseModel):
    id: uuid.UUID
    enabled: bool


class CodeRedStepsOut(BaseModel):
    language: str
    fallback: bool
    steps: list[str]
    honest_limits: str
    stopncii_url: str
    take_it_down_url: str


class TakedownPackIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    platforms: list[Platform] = Field(min_length=1, max_length=5)
    case_id: uuid.UUID | None = None
    urls: list[str] = Field(default_factory=list, max_length=20)
    account_handles: list[str] = Field(default_factory=list, max_length=20)
    date_first_seen: str = Field(default="", max_length=64)
    neutral_summary: str = Field(default="", max_length=1000)
    evidence_refs: list[str] = Field(default_factory=list, max_length=20)
    lang: str | None = Field(default=None, max_length=16)


class PlatformPackOut(BaseModel):
    platform: str
    report_category: str
    text: str
    last_verified: str
    todo_verify: bool
    followup_at: datetime
    auto_submitted: bool = False


class TakedownPackOut(BaseModel):
    language: str
    fallback: bool
    needs_native_review: bool
    packs: list[PlatformPackOut]


@router.post(
    "/photo/hashes",
    response_model=HashOut,
    status_code=201,
    dependencies=[Depends(rate_limit("photo_hash", limit=60, window_s=60))],
    summary="Register a client-computed perceptual hash (never an image).",
)
async def create_photo_hash(
    body: HashRegisterIn,
    request: Request,
    principal: CurrentUser,
    db: DB,
    templates: TemplatesDep,
) -> HashOut:
    if body.under_18:
        raise _minor_refusal(templates, body.lang, request.headers.get("accept-language"))
    if len(body.hash_hex) != ALGO_HEX_LEN[body.algo]:
        raise ProblemError(422, "invalid_hash_length")
    label_bytes = _b64u_decode(body.label_ct) if body.label_ct else None
    row = await register_hash(
        db,
        user_id=principal.user_id,
        algo=body.algo,
        hash_hex=body.hash_hex,
        label_ct=label_bytes,
        share_with_groups=body.share_with_groups,
    )
    log.info("photo_hash_registered", algo=row.algo)
    return HashOut(
        id=row.id,
        algo=row.algo,
        hash_hex=bytes(row.hash).hex(),
        share_with_groups=row.share_with_groups,
        created_at=row.created_at,
    )


@router.get("/photo/hashes", response_model=list[HashOut], summary="List protected hashes.")
async def get_photo_hashes(principal: CurrentUser, db: DB) -> list[HashOut]:
    rows = await list_hashes(db, user_id=principal.user_id)
    return [
        HashOut(
            id=r.id,
            algo=r.algo,
            hash_hex=bytes(r.hash).hex(),
            share_with_groups=r.share_with_groups,
            created_at=r.created_at,
        )
        for r in rows
    ]


@router.delete("/photo/hashes/{hash_id}", status_code=204, summary="Delete a protected hash.")
async def remove_photo_hash(hash_id: uuid.UUID, principal: CurrentUser, db: DB) -> None:
    await delete_hash(db, user_id=principal.user_id, hash_id=hash_id)


@router.post(
    "/photo/check",
    response_model=HashCheckOut,
    dependencies=[Depends(rate_limit("photo_check", limit=60, window_s=60))],
    summary="Check a perceptual hash against stored hashes by Hamming distance.",
)
async def check_photo_hash(
    body: HashCheckIn,
    request: Request,
    principal: CurrentUser,
    db: DB,
    templates: TemplatesDep,
) -> HashCheckOut:
    if body.under_18:
        raise _minor_refusal(templates, body.lang, request.headers.get("accept-language"))
    if len(body.hash_hex) != ALGO_HEX_LEN[body.algo]:
        raise ProblemError(422, "invalid_hash_length")
    lang = negotiate(body.lang, request.headers.get("accept-language"))
    out = await check_hash(
        db,
        user_id=principal.user_id,
        algo=body.algo,
        hash_hex=body.hash_hex,
        threshold=body.threshold,
    )
    limits_r = templates.get("photo", "honest_limits", lang)
    stop_r = templates.get("photo", "stopncii_guidance", lang)
    return HashCheckOut(
        matched=out.matched,
        best_similarity=out.best_similarity,
        min_distance=out.min_distance,
        matches=[
            HashMatchOut(
                hash_id=m.hash_id, algo=m.algo, distance=m.distance, similarity=m.similarity
            )
            for m in out.matches
        ],
        honest_limits=limits_r.text,
        stopncii_guidance=stop_r.text,
        stopncii_url=STOPNCII_URL,
    )


@router.post(
    "/photo/group-blocklist",
    response_model=GroupBlocklistOut,
    summary="Opt a Telegram group in or out of Hash-Shield matching (FR-TG-8).",
)
async def upsert_group_blocklist(
    body: GroupBlocklistIn,
    principal: CurrentUser,
    db: DB,
    settings: SettingsDep,
) -> GroupBlocklistOut:
    entry = await set_group_blocklist(
        db,
        pepper=pepper_bytes(settings),
        chat_id=body.telegram_chat_id,
        created_by=principal.user_id,
        enabled=body.enabled,
    )
    return GroupBlocklistOut(id=entry.id, enabled=entry.enabled)


@router.get("/codered/steps", response_model=CodeRedStepsOut, summary="Calm Code Red steps.")
def codered_steps(
    request: Request, templates: TemplatesDep, lang: str | None = None
) -> CodeRedStepsOut:
    target = negotiate(lang, request.headers.get("accept-language"))
    steps, fallback = render_codered_steps(templates, target)
    limits = templates.get("photo", "honest_limits", target)
    return CodeRedStepsOut(
        language=target,
        fallback=fallback or limits.fallback,
        steps=steps,
        honest_limits=limits.text,
        stopncii_url=STOPNCII_URL,
        take_it_down_url=TAKE_IT_DOWN_URL,
    )


@router.post(
    "/codered/takedown-pack",
    response_model=TakedownPackOut,
    dependencies=[Depends(rate_limit("takedown", limit=30, window_s=60))],
    summary="Generate platform-specific takedown packs and log follow-up reminders.",
)
async def create_takedown_pack(
    body: TakedownPackIn,
    request: Request,
    principal: CurrentUser,
    db: DB,
    templates: TemplatesDep,
) -> TakedownPackOut:
    target = negotiate(body.lang, request.headers.get("accept-language"))
    packs: list[PlatformPackOut] = []
    any_fallback = False
    any_review = False
    seen: set[Platform] = set()
    for plat in body.platforms:
        if plat in seen:
            continue
        seen.add(plat)
        rendered = render_takedown_pack(
            templates,
            platform=plat,
            lang=target,
            urls=body.urls,
            account_handles=body.account_handles,
            date_first_seen=body.date_first_seen,
            neutral_summary=body.neutral_summary,
            evidence_refs=body.evidence_refs,
        )
        _row, followup = await record_takedown_log(
            db, user_id=principal.user_id, case_id=body.case_id, platform=plat
        )
        any_fallback |= rendered.fallback
        any_review |= rendered.needs_native_review
        packs.append(
            PlatformPackOut(
                platform=plat,
                report_category=rendered.report_category,
                text=rendered.text,
                last_verified=rendered.last_verified,
                todo_verify=rendered.todo_verify,
                followup_at=followup,
                auto_submitted=False,
            )
        )
    log.info("takedown_pack_generated", count=len(packs))
    return TakedownPackOut(
        language=target,
        fallback=any_fallback,
        needs_native_review=any_review,
        packs=packs,
    )

"""Telegram webhook, one-time link-code, and app share-in (/ingest) endpoints."""

from __future__ import annotations

import time
import uuid
from datetime import datetime
from typing import Annotated

from aiogram import Bot, Dispatcher
from aiogram.types import Update
from fastapi import APIRouter, Depends, Header, Request
from nacl.signing import SigningKey
from pydantic import BaseModel, ConfigDict, Field

from app.ai.detect import Detector
from app.ai.llm import LLMGateway
from app.auth.consent import has_consent
from app.auth.deps import DB, RedisDep, SettingsDep, get_resources
from app.auth.rbac import CurrentUser
from app.auth.tokens import pepper_bytes, safe_equal
from app.core.audit import record as audit
from app.core.errors import ProblemError
from app.core.i18n import TemplateCatalog
from app.core.logging import get_logger
from app.core.ratelimit import rate_limit
from app.core.resources import Resources
from app.telegram.handlers import BotContext
from app.telegram.ingest import seal_and_append_transient
from app.telegram.linking import LINK_CODE_TTL_S, issue_link_code, link_status_for_user, unlink_user

log = get_logger(__name__)
router = APIRouter(tags=["telegram", "ingest"])

MAX_INGEST_TEXT = 5000


class LinkCodeOut(BaseModel):
    code: str = Field(description="One-time code to send via `/start <code>` in Telegram.")
    expires_in: int


class TelegramStatusOut(BaseModel):
    linked: bool
    linked_at: datetime | None = None
    bot_username: str | None = Field(
        default=None, description="For the t.me deep link; null when not configured."
    )


class UnlinkOut(BaseModel):
    unlinked: int = Field(description="Number of active links that were removed.")


class WebhookOut(BaseModel):
    ok: bool


class IngestIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(
        min_length=1, max_length=MAX_INGEST_TEXT, description="Shared text. Sealed then discarded."
    )
    case_id: uuid.UUID | None = None
    sender_hint: str | None = Field(default=None, max_length=120)
    deep: bool = Field(
        default=False,
        description="Run Stage-2 deep check if true (requires active `deep_check` consent).",
    )


class IngestOut(BaseModel):
    case_id: uuid.UUID
    item_id: uuid.UUID
    seq: int
    item_hash: str
    chain_hash: str
    receipt_signature: str
    key_id: str
    severity: str
    category: str
    reason_codes: list[str]


def _verify_webhook_secret(
    path_secret: str, header_secret: str | None, expected_secret: str
) -> None:
    if not expected_secret:
        raise ProblemError(403, "webhook_forbidden", detail="Telegram webhook not configured.")
    if not safe_equal(path_secret, expected_secret):
        raise ProblemError(403, "webhook_forbidden", detail="Invalid webhook secret.")
    if not header_secret or not safe_equal(header_secret, expected_secret):
        raise ProblemError(403, "webhook_forbidden", detail="Invalid secret token header.")


@router.post(
    "/telegram/link-code",
    response_model=LinkCodeOut,
    dependencies=[Depends(rate_limit("tg_link_code", limit=10, window_s=60))],
    summary="Generate a one-time Telegram link code (FR-TG-1).",
)
async def create_link_code(
    principal: CurrentUser, redis: RedisDep, settings: SettingsDep
) -> LinkCodeOut:
    code = await issue_link_code(redis, pepper_bytes(settings), principal.user_id)
    log.info("tg_link_code_issued", user_id=str(principal.user_id))
    return LinkCodeOut(code=code, expires_in=LINK_CODE_TTL_S)


@router.get(
    "/telegram/status",
    response_model=TelegramStatusOut,
    summary="Whether her account is linked to the Telegram bot (K2). No Telegram id is returned.",
)
async def telegram_status(
    principal: CurrentUser, db: DB, settings: SettingsDep
) -> TelegramStatusOut:
    link = await link_status_for_user(db, principal.user_id)
    bot = settings.telegram_bot_username.strip().lstrip("@") or None
    return TelegramStatusOut(
        linked=link is not None, linked_at=link.linked_at if link else None, bot_username=bot
    )


@router.post(
    "/telegram/unlink",
    response_model=UnlinkOut,
    dependencies=[Depends(rate_limit("tg_unlink", limit=10, window_s=60))],
    summary="Unlink the Telegram bot from her account (K2, FR-TG-7). Sealed evidence stays.",
)
async def telegram_unlink(principal: CurrentUser, db: DB) -> UnlinkOut:
    n = await unlink_user(db, principal.user_id)
    await audit(
        db,
        actor_kind="user",
        actor_id=principal.user_id,
        action="telegram.unlink",
        meta={"count": n},
    )
    log.info("tg_unlinked", user_id=str(principal.user_id), count=n)
    return UnlinkOut(unlinked=n)


@router.post(
    "/telegram/webhook/{secret}",
    response_model=WebhookOut,
    summary="aiogram 3 Telegram webhook (verifies path secret and secret-token header).",
)
async def telegram_webhook(
    secret: str,
    request: Request,
    db: DB,
    redis: RedisDep,
    settings: SettingsDep,
    resources: Annotated[Resources, Depends(get_resources)],
    x_telegram_bot_api_secret_token: Annotated[str | None, Header()] = None,
) -> WebhookOut:
    expected = settings.telegram_webhook_secret.get_secret_value().strip()
    _verify_webhook_secret(secret, x_telegram_bot_api_secret_token, expected)

    bot: Bot | None = getattr(request.app.state, "telegram_bot", None)
    if bot is None:
        raise ProblemError(503, "telegram_not_configured", detail="Telegram bot is not configured.")

    payload = await request.json()
    update = Update.model_validate(payload, context={"bot": bot})
    dp: Dispatcher = request.app.state.telegram_dp
    detector: Detector = request.app.state.detector.get()
    llm: LLMGateway = request.app.state.llm
    templates: TemplateCatalog = request.app.state.templates
    signing_key: SigningKey = request.app.state.signing_key

    ctx = BotContext(
        db=db,
        redis=redis,
        settings=settings,
        detector=detector,
        llm=llm,
        templates=templates,
        s3=resources.s3,
        signing_key=signing_key,
    )
    await dp.feed_update(bot, update, ctx=ctx)
    return WebhookOut(ok=True)


@router.post(
    "/ingest",
    response_model=IngestOut,
    dependencies=[Depends(rate_limit("ingest", limit=30, window_s=60))],
    summary="Share-in path: classify transiently, seal to user's public key, extend chain.",
)
async def ingest(
    body: IngestIn,
    request: Request,
    principal: CurrentUser,
    db: DB,
    settings: SettingsDep,
    resources: Annotated[Resources, Depends(get_resources)],
) -> IngestOut:
    started = time.perf_counter()
    detector: Detector = request.app.state.detector.get()
    llm: LLMGateway = request.app.state.llm
    signing_key: SigningKey = request.app.state.signing_key

    if body.deep:
        if not await has_consent(db, principal.user_id, "deep_check"):
            raise ProblemError(403, "consent_required", extra={"purpose": "deep_check"})
        outcome = await detector.detect_deep(body.text, llm)
        detection = outcome.result
    else:
        detection = detector.detect(body.text)

    sealed = await seal_and_append_transient(
        db,
        s3=resources.s3,
        bucket=settings.s3_bucket,
        signing_key=signing_key,
        user_id=principal.user_id,
        text=body.text,
        detection=detection,
        source="share",
        case_id=body.case_id,
        sender_hint=body.sender_hint,
    )
    top_cat = (
        max(detection.categories, key=lambda c: detection.categories[c])
        if detection.categories
        else "safe"
    )
    log.info(
        "ingest_sealed",
        size=len(body.text),
        severity=detection.severity.label,
        seq=sealed.seq,
        ms=round((time.perf_counter() - started) * 1000, 1),
    )
    return IngestOut(
        case_id=sealed.case_id,
        item_id=sealed.item_id,
        seq=sealed.seq,
        item_hash=sealed.item_hash,
        chain_hash=sealed.chain_hash,
        receipt_signature=sealed.receipt_signature_b64,
        key_id=sealed.key_id,
        severity=detection.severity.label,
        category=top_cat,
        reason_codes=list(detection.reason_codes),
    )

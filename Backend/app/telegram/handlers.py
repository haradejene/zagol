"""aiogram 3 message and command handlers for the Zagol Telegram bot (SRS 4.6)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from aiogram import F, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import Message
from nacl.signing import SigningKey
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.advocate.audit import audit
from app.ai.detect import Detector
from app.ai.llm import LLMGateway
from app.ai.templates import render_explanation
from app.auth.consent import has_consent
from app.auth.tokens import pepper_bytes, secret_key_bytes
from app.circle import service as circle_service
from app.core.errors import ProblemError
from app.core.i18n import SUPPORTED, Lang, TemplateCatalog, normalize_lang
from app.core.logging import get_logger
from app.core.settings import Settings
from app.telegram.groups import configure_group, evaluate_group_message
from app.telegram.ingest import delete_user_vault_data, seal_and_append_transient
from app.telegram.linking import (
    consume_link_code,
    delete_links_for_user,
    find_linked_user,
    unlink_telegram_user,
)

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client

log = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class BotContext:
    db: AsyncSession
    redis: Redis
    settings: Settings
    detector: Detector
    llm: LLMGateway
    templates: TemplateCatalog
    s3: S3Client
    signing_key: SigningKey


def _lang_for(user_lang: str | None, tg_lang: str | None) -> Lang:
    return normalize_lang(user_lang) or normalize_lang(tg_lang) or "en"


def _tg_text(templates: TemplateCatalog, key: str, lang: Lang, **params: object) -> str:
    return templates.get("telegram", key, lang, **params).text


def build_tg_router() -> Router:
    """Create a fresh aiogram Router per Dispatcher (avoids shared mutable state across apps)."""
    r = Router(name="zagol-telegram")
    r.message.register(handle_start, Command("start"))
    r.message.register(handle_lang, Command("lang"))
    r.message.register(handle_unlink, Command("unlink"))
    r.message.register(handle_delete_all, Command("delete_all"))
    r.message.register(handle_protect, Command("protect"), F.chat.type.in_({"group", "supergroup"}))
    r.message.register(
        handle_group_message, F.chat.type.in_({"group", "supergroup"}), F.text | F.caption
    )
    r.message.register(handle_private_forward, F.chat.type == "private", F.text | F.caption)
    return r


async def handle_start(message: Message, command: CommandObject, ctx: BotContext) -> None:
    if message.from_user is None:
        return
    lang = _lang_for(None, message.from_user.language_code)
    code = (command.args or "").strip()
    if not code:
        await message.answer(_tg_text(ctx.templates, "welcome", lang))
        return
    if code.startswith(circle_service.INVITE_PREFIX):
        await _accept_circle_invite(message, code[len(circle_service.INVITE_PREFIX) :], lang, ctx)
        return

    link = await consume_link_code(
        ctx.redis,
        ctx.db,
        pepper=pepper_bytes(ctx.settings),
        secret_key=secret_key_bytes(ctx.settings),
        code=code,
        telegram_user_id=message.from_user.id,
        chat_id=message.chat.id,
    )
    if link is None:
        log.info("tg_link_failed")
        await message.answer(_tg_text(ctx.templates, "bad_code", lang))
        return
    log.info("tg_linked", user_id=str(link.user_id))
    await message.answer(_tg_text(ctx.templates, "linked", lang))


async def _accept_circle_invite(message: Message, token: str, lang: Lang, ctx: BotContext) -> None:
    """Trusted Circle invitation (FR-CIR-1). Pressing Start is what lets the bot message them."""
    if message.from_user is None:
        return
    secret = secret_key_bytes(ctx.settings)
    row = await circle_service.accept_via_telegram(
        ctx.db,
        token=token,
        telegram_user_id=message.from_user.id,
        chat_id=message.chat.id,
        secret_key=secret,
        pepper=pepper_bytes(ctx.settings),
    )
    if row is None:
        log.info("circle_accept_failed")
        await message.answer(ctx.templates.get("circle", "bad_invite", lang).text)
        return
    alias = circle_service.open_text(row.alias_ct, secret) if row.alias_ct else None
    who = alias or ctx.templates.get("circle", "default_alias", lang).text
    log.info("circle_accepted", channel="telegram")
    await message.answer(ctx.templates.get("circle", "accepted", lang, alias=who).text)


async def handle_lang(message: Message, command: CommandObject, ctx: BotContext) -> None:
    if message.from_user is None:
        return
    pepper = pepper_bytes(ctx.settings)
    user = await find_linked_user(ctx.db, pepper, message.from_user.id)
    cur_lang = _lang_for(user.language if user else None, message.from_user.language_code)
    arg = normalize_lang((command.args or "").strip())
    if arg is None or arg not in SUPPORTED:
        await message.answer(_tg_text(ctx.templates, "lang_invalid", cur_lang))
        return
    if user is not None:
        user.language = arg
        await ctx.db.flush()
    await message.answer(_tg_text(ctx.templates, "lang_updated", arg, lang_code=arg))


async def handle_unlink(message: Message, ctx: BotContext) -> None:
    if message.from_user is None:
        return
    pepper = pepper_bytes(ctx.settings)
    user = await find_linked_user(ctx.db, pepper, message.from_user.id)
    lang = _lang_for(user.language if user else None, message.from_user.language_code)
    ok = await unlink_telegram_user(ctx.db, pepper, message.from_user.id)
    key = "unlinked" if ok else "not_linked"
    log.info("tg_unlink", ok=ok)
    await message.answer(_tg_text(ctx.templates, key, lang))


async def handle_delete_all(message: Message, ctx: BotContext) -> None:
    if message.from_user is None:
        return
    pepper = pepper_bytes(ctx.settings)
    user = await find_linked_user(ctx.db, pepper, message.from_user.id)
    lang = _lang_for(user.language if user else None, message.from_user.language_code)
    if user is None:
        await message.answer(_tg_text(ctx.templates, "not_linked", lang))
        return
    deleted_count = await delete_user_vault_data(ctx.db, ctx.s3, ctx.settings.s3_bucket, user.id)
    await delete_links_for_user(ctx.db, user.id)
    await audit(
        ctx.db,
        actor_kind="user",
        actor_id=user.id,
        action="telegram.delete_all",
        target_kind="user",
        target_id=user.id,
        deleted_count=deleted_count,
    )
    log.info("tg_delete_all", user_id=str(user.id))
    await message.answer(_tg_text(ctx.templates, "deleted_all", lang))


async def handle_protect(message: Message, command: CommandObject, ctx: BotContext) -> None:
    if message.from_user is None:
        return
    pepper = pepper_bytes(ctx.settings)
    user = await find_linked_user(ctx.db, pepper, message.from_user.id)
    lang = _lang_for(user.language if user else None, message.from_user.language_code)
    if user is None:
        await message.answer(_tg_text(ctx.templates, "group_admin_only", lang))
        return
    arg = (command.args or "medium").strip().lower()
    sensitivity = arg if arg in ("low", "medium", "high", "critical") else "medium"
    cfg = await configure_group(
        ctx.db,
        pepper=pepper,
        chat_id=message.chat.id,
        owner_user_id=user.id,
        sensitivity=sensitivity,
        mode="flag_only",
    )
    log.info("tg_group_configured", sensitivity=cfg.sensitivity, mode=cfg.mode)
    await message.answer(
        _tg_text(ctx.templates, "group_protected", lang, sensitivity=cfg.sensitivity, mode=cfg.mode)
    )


async def handle_group_message(message: Message, ctx: BotContext) -> None:
    text = message.text or message.caption or ""
    if not text.strip():
        return
    ev = await evaluate_group_message(
        ctx.db,
        pepper=pepper_bytes(ctx.settings),
        detector=ctx.detector,
        s3=ctx.s3,
        bucket=ctx.settings.s3_bucket,
        signing_key=ctx.signing_key,
        chat_id=message.chat.id,
        text=text,
        sender_hint=str(message.from_user.id) if message.from_user else None,
    )
    if ev.flagged:
        log.info("tg_group_flagged", severity=ev.severity.label, mode=ev.mode)
        await message.answer(
            _tg_text(ctx.templates, "group_flagged", "en", severity=ev.severity.label)
        )


async def handle_private_forward(message: Message, ctx: BotContext) -> None:
    if message.from_user is None:
        return
    text = message.text or message.caption or ""
    if not text.strip():
        return

    pepper = pepper_bytes(ctx.settings)
    user = await find_linked_user(ctx.db, pepper, message.from_user.id)
    lang = _lang_for(user.language if user else None, message.from_user.language_code)
    if user is None:
        await message.answer(_tg_text(ctx.templates, "not_linked", lang))
        return

    use_deep = ctx.llm.enabled and await has_consent(ctx.db, user.id, "deep_check")
    degraded = False
    unreviewed = False
    if use_deep:
        outcome = await ctx.detector.detect_deep(text, ctx.llm)
        detection = outcome.result
        degraded = outcome.degraded
        unreviewed = outcome.unreviewed
    else:
        detection = ctx.detector.detect(text)

    try:
        sealed = await seal_and_append_transient(
            ctx.db,
            s3=ctx.s3,
            bucket=ctx.settings.s3_bucket,
            signing_key=ctx.signing_key,
            user_id=user.id,
            text=text,
            detection=detection,
            source="telegram",
        )
    except ProblemError as exc:
        if exc.code == "keybag_required":
            await message.answer(_tg_text(ctx.templates, "keybag_missing", lang))
            return
        raise

    exp = render_explanation(
        detection, ctx.templates, lang, degraded=degraded, unreviewed=unreviewed
    )
    e2ee = _tg_text(ctx.templates, "e2ee_notice", lang)
    reply = _tg_text(
        ctx.templates,
        "forward_sealed",
        lang,
        severity=detection.severity.label,
        confidence_pct=round(detection.confidence * 100),
        why_flagged=exp.why_flagged,
        guidance=exp.guidance,
        seq=sealed.seq,
        disclaimer=exp.disclaimer,
        helplines=exp.helplines,
        e2ee_notice=e2ee,
    )
    log.info("tg_forward_sealed", size=len(text), severity=detection.severity.label, seq=sealed.seq)
    await message.answer(reply)

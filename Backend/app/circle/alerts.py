"""Trusted Circle alerts (FR-CIR-2, FR-CIR-4): neutral text, no content, location only on opt-in.

- `create_alert` writes an `alerts` row (kind + counts only).
- `deliver_alert` sends to accepted contacts, Telegram first, then SMS (provider interface). Text
  comes from `circle.yaml` templates; her optional location is passed in memory only, never
  stored, queued or logged.
- `retry_failed_deliveries` is the arq job (payload: alert id only). Retries never include location.
- `purge_alerts` deletes rows older than ALERT_TTL_DAYS (30 by default).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Final, Protocol

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.auth.otp import SmsProvider
from app.auth.tokens import secret_key_bytes
from app.circle.service import accepted_contacts, open_text
from app.core.i18n import Lang, TemplateCatalog
from app.core.ids import new_id
from app.core.logging import get_logger
from app.core.settings import Settings
from app.core.time import utcnow
from app.db.models.circle import Alert, TrustedContact
from app.telegram.alerts import CircleAlertSender

log = get_logger(__name__)
ALERT_TEMPLATE: Final = {"help": "alert_help", "duress": "alert_duress", "danger": "alert_danger"}


@dataclass(frozen=True, slots=True)
class Location:
    lat: float
    lon: float


@dataclass(frozen=True, slots=True)
class DeliveryResult:
    recipients: int
    delivered: int
    failed: int


class AlertChannels(Protocol):
    telegram: CircleAlertSender | None
    sms: SmsProvider


@dataclass
class Channels:
    telegram: CircleAlertSender | None
    sms: SmsProvider


def render_alert(
    templates: TemplateCatalog, lang: Lang, kind: str, alias: str | None, loc: Location | None
) -> str:
    who = alias or templates.get("circle", "default_alias", lang).text
    text = templates.get("circle", ALERT_TEMPLATE[kind], lang, alias=who).text
    if loc is not None:
        extra = templates.get("circle", "alert_location", lang, lat=f"{loc.lat:.5f}",
                              lon=f"{loc.lon:.5f}").text  # fmt: skip
        text = f"{text}\n{extra}"
    return text


async def create_alert(db: AsyncSession, *, user_id: uuid.UUID, kind: str) -> Alert:
    if kind not in ALERT_TEMPLATE:
        raise ValueError("unknown alert kind")
    recipients = len(await accepted_contacts(db, user_id))
    row = Alert(id=new_id(), user_id=user_id, kind=kind, recipients=recipients)
    db.add(row)
    await db.flush()
    return row


async def _send_one(
    contact: TrustedContact, text: str, channels: AlertChannels, secret_key: bytes
) -> bool:
    if contact.contact_ct is None:
        return False
    try:
        address = open_text(contact.contact_ct, secret_key)
        if contact.channel == "telegram":
            if channels.telegram is None:
                return False
            return await channels.telegram.send_alert(int(address), text)
        await channels.sms.send(address, text)
        return True
    except Exception as exc:  # delivery must never crash the alert; log the type only
        log.warning(
            "circle_alert_send_failed", channel=contact.channel, exc_type=type(exc).__name__
        )
        return False


async def deliver_alert(
    sessionmaker: async_sessionmaker[AsyncSession],
    *,
    alert_id: uuid.UUID,
    channels: AlertChannels,
    templates: TemplateCatalog,
    secret_key: bytes,
    lang: Lang,
    location: Location | None = None,
) -> DeliveryResult:
    async with sessionmaker() as db:
        alert = await db.get(Alert, alert_id)
        if alert is None:
            return DeliveryResult(0, 0, 0)
        contacts = await accepted_contacts(db, alert.user_id)
        delivered = failed = 0
        for c in contacts:  # accepted_contacts orders Telegram first
            alias = open_text(c.alias_ct, secret_key) if c.alias_ct else None
            text = render_alert(templates, lang, alert.kind, alias, location)
            if await _send_one(c, text, channels, secret_key):
                delivered += 1
            else:
                failed += 1
        alert.recipients, alert.delivered, alert.failed = len(contacts), delivered, failed
        if delivered:
            alert.delivered_at = utcnow()
        await db.commit()
    log.info("circle_alert_delivered", alert_id=str(alert_id), recipients=len(contacts),
             delivered=delivered, failed=failed)  # fmt: skip
    return DeliveryResult(len(contacts), delivered, failed)


async def retry_failed_deliveries(ctx: dict[str, Any], alert_id: str) -> int:
    """arq job (payload: the alert id only). Retries only when nobody was reached, so a contact
    never gets the same alert twice; the retry text is neutral and never includes location."""
    sessionmaker: async_sessionmaker[AsyncSession] = ctx["sessionmaker"]
    settings: Settings = ctx["settings"]
    async with sessionmaker() as db:
        alert = await db.get(Alert, uuid.UUID(alert_id))
        if alert is None or alert.delivered > 0:
            return 0
    res = await deliver_alert(
        sessionmaker,
        alert_id=uuid.UUID(alert_id),
        channels=ctx["channels"],
        templates=ctx["templates"],
        secret_key=secret_key_bytes(settings),
        lang="en",
    )
    return res.delivered


async def purge_alerts(db: AsyncSession, *, ttl_days: int, now: datetime | None = None) -> int:
    cutoff = (now or utcnow()) - timedelta(days=ttl_days)
    res = await db.execute(delete(Alert).where(Alert.sent_at < cutoff))
    return int(getattr(res, "rowcount", 0) or 0)

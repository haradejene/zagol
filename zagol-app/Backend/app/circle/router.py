"""Trusted Circle API (SRS 4.11, ARCHITECTURE section 6). All routes are Tier 1 (FR-REG-4).

Owner routes: invitations, contacts, alerts, duress alert, Danger Protocol, take-over grant/revoke.
Contact routes: accept by phone link, register a public key, read take-over items in scope.
No route returns or logs abuse content; alerts are neutral and location is opt-in.
"""

from __future__ import annotations

import base64
import binascii
import re
import uuid
from datetime import datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.ai.danger import DangerAssessment, assess_danger
from app.ai.router import DetectorDep, TemplatesDep
from app.ai.safety_router import ProtocolOut, build_protocol
from app.auth.deps import DB, SettingsDep, get_resources
from app.auth.rbac import CurrentUser, MaybePrincipal
from app.auth.tokens import pepper_bytes, secret_key_bytes
from app.circle import service
from app.circle.alerts import Channels, Location, create_alert, deliver_alert
from app.core.errors import ProblemError
from app.core.i18n import Lang, negotiate
from app.core.logging import get_logger
from app.core.ratelimit import rate_limit
from app.core.resources import Resources
from app.core.settings import Settings
from app.telegram.alerts import TelegramCircleAlertSender
from app.vault import service as vault_service

log = get_logger(__name__)
router = APIRouter(prefix="/circle", tags=["circle"])
ResourcesDep = Annotated[Resources, Depends(get_resources)]
_E164 = re.compile(r"^\+[1-9]\d{7,14}$")


def _b64u(data: str, field: str, *, max_len: int) -> bytes:
    try:
        raw = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))
    except (binascii.Error, ValueError):
        raise ProblemError(422, "invalid_base64", extra={"field": field}) from None
    if not raw or len(raw) > max_len:
        raise ProblemError(422, "invalid_length", extra={"field": field})
    return raw


def _enc(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def channels_for(request: Request) -> Channels:
    sender = getattr(request.app.state, "circle_telegram", None)
    if sender is None and getattr(request.app.state, "telegram_bot", None) is not None:
        sender = TelegramCircleAlertSender(request.app.state.telegram_bot)
    return Channels(telegram=sender, sms=request.app.state.sms_provider)


ChannelsDep = Annotated[Channels, Depends(channels_for)]


# ---------------------------------------------------------------- invitations and contacts


class InviteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    channel: Literal["telegram", "phone"]
    phone: str | None = Field(default=None, description="E.164, phone channel only")
    alias: str | None = Field(
        default=None, max_length=40, description="How alerts name her to this contact (optional)"
    )
    label_ct: str | None = Field(
        default=None, max_length=512, description="Her client-encrypted label (base64url)"
    )

    @model_validator(mode="after")
    def _phone(self) -> InviteIn:
        if self.channel == "phone" and not (self.phone and _E164.match(self.phone)):
            raise ValueError("phone must be E.164 for the phone channel")
        if self.channel == "telegram" and self.phone:
            raise ValueError("phone is only for the phone channel")
        return self


class InviteOut(BaseModel):
    id: uuid.UUID
    channel: str
    state: str
    invite_token: str = Field(description="One-time; shown once. She shares it herself.")
    telegram_start_param: str | None = Field(description="Use as t.me/<bot>?start=<this>")
    telegram_link: str | None
    expires_at: datetime
    instructions: str


class ContactOut(BaseModel):
    id: uuid.UUID
    channel: str
    state: str
    label_ct: str | None
    created_at: datetime
    accepted_at: datetime | None
    can_take_over: bool
    takeover_items: int


@router.post(
    "/contacts",
    response_model=InviteOut,
    status_code=201,
    dependencies=[Depends(rate_limit("circle_invite", limit=10, window_s=3600))],
    summary="Invite a trusted contact (max 5). The contact must accept; nobody is messaged first.",
)
async def invite_contact(
    body: InviteIn,
    request: Request,
    principal: CurrentUser,
    db: DB,
    settings: SettingsDep,
    templates: TemplatesDep,
) -> InviteOut:
    inv = await service.create_invitation(
        db,
        user_id=principal.user_id,
        channel=body.channel,
        phone_e164=body.phone,
        alias=body.alias,
        label_ct=_b64u(body.label_ct, "label_ct", max_len=384) if body.label_ct else None,
        secret_key=secret_key_bytes(settings),
        pepper=pepper_bytes(settings),
        ttl=timedelta(hours=settings.circle_invite_ttl_hours),
        max_contacts=settings.circle_max_contacts,
    )
    start = f"{service.INVITE_PREFIX}{inv.token}" if body.channel == "telegram" else None
    bot = settings.telegram_bot_username.strip().lstrip("@")
    log.info("circle_invited", channel=body.channel)
    return InviteOut(
        id=inv.contact.id,
        channel=inv.contact.channel,
        state=inv.contact.state,
        invite_token=inv.token,
        telegram_start_param=start,
        telegram_link=f"https://t.me/{bot}?start={start}" if start and bot else None,
        expires_at=inv.expires_at,
        instructions=templates.get(
            "circle", "invite_instructions", negotiate(principal.language)
        ).text,
    )


@router.get("/contacts", response_model=list[ContactOut], summary="Her active trusted contacts.")
async def get_contacts(principal: CurrentUser, db: DB) -> list[ContactOut]:
    return [
        ContactOut(
            id=c.id,
            channel=c.channel,
            state=c.state,
            label_ct=_enc(c.label_ct) if c.label_ct else None,
            created_at=c.created_at,
            accepted_at=c.accepted_at,
            can_take_over=c.contact_user_id is not None and c.contact_public_key is not None,
            takeover_items=n,
        )
        for c, n in await service.list_contacts(db, principal.user_id)
    ]


@router.delete(
    "/contacts/{contact_id}",
    status_code=204,
    summary="Remove a contact; ends their alerts and every take-over grant at once.",
)
async def delete_contact(contact_id: uuid.UUID, principal: CurrentUser, db: DB) -> Response:
    await service.revoke_contact(db, user_id=principal.user_id, contact_id=contact_id)
    log.info("circle_contact_revoked")
    return Response(status_code=204)


class AcceptIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str = Field(min_length=16, max_length=64)
    public_key: str | None = Field(
        default=None, description="Signed-in contacts: X25519 public key (base64url) for take-over"
    )


class AcceptOut(BaseModel):
    accepted: Literal[True] = True
    linked_account: bool


@router.post(
    "/invitations/accept",
    response_model=AcceptOut,
    dependencies=[Depends(rate_limit("circle_accept", limit=10, window_s=600))],
    summary="Phone-link acceptance by the contact (Telegram invites are accepted in the bot).",
)
async def accept_invitation(
    body: AcceptIn, principal: MaybePrincipal, db: DB, settings: SettingsDep
) -> AcceptOut:
    pk = _b64u(body.public_key, "public_key", max_len=32) if body.public_key else None
    if pk is not None and (principal is None or len(pk) != 32):
        raise ProblemError(422, "invalid_public_key")
    row = await service.accept_via_link(
        db,
        token=body.token,
        secret_key=secret_key_bytes(settings),
        contact_user_id=principal.user_id if principal else None,
        public_key=pk,
    )
    log.info("circle_accepted", channel=row.channel)
    return AcceptOut(linked_account=row.contact_user_id is not None)


class PublicKeyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    public_key: str


@router.put(
    "/memberships/{contact_id}/public-key",
    status_code=204,
    summary="A signed-in contact registers the key take-over items are re-wrapped to.",
)
async def put_public_key(
    contact_id: uuid.UUID, body: PublicKeyIn, principal: CurrentUser, db: DB
) -> Response:
    pk = _b64u(body.public_key, "public_key", max_len=32)
    if len(pk) != 32:
        raise ProblemError(422, "invalid_public_key")
    await service.set_contact_public_key(
        db, contact_user_id=principal.user_id, contact_id=contact_id, public_key=pk
    )
    return Response(status_code=204)


# ---------------------------------------------------------------- alerts


class LocationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)


class AlertIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    share_location: bool = Field(default=False, description="Off by default (FR-CIR-2)")
    location: LocationIn | None = Field(default=None, description="Only with share_location")
    lang: str | None = Field(default=None, max_length=16)

    @model_validator(mode="after")
    def _opt_in(self) -> AlertIn:
        if self.location is not None and not self.share_location:
            raise ValueError("location is sent only when share_location is true")
        return self


class AlertOut(BaseModel):
    alert_id: uuid.UUID
    status: Literal["queued"] = "queued"
    recipients: int = Field(description="Accepted contacts the alert goes to")


def _alert_lang(body: AlertIn, request: Request) -> Lang:
    return negotiate(body.lang, request.headers.get("accept-language"))


async def _send_alert(
    kind: str,
    body: AlertIn,
    request: Request,
    principal: CurrentUser,
    db: DB,
    settings: Settings,
    templates: TemplatesDep,
    channels: Channels,
    background: BackgroundTasks,
) -> AlertOut:
    row = await create_alert(db, user_id=principal.user_id, kind=kind)
    alert_id, recipients = row.id, row.recipients
    await db.commit()  # the background delivery reads the row from its own session
    loc = (
        Location(body.location.lat, body.location.lon)
        if body.share_location and body.location
        else None
    )
    background.add_task(
        deliver_alert,
        request.app.state.sessionmaker,
        alert_id=alert_id,
        channels=channels,
        templates=templates,
        secret_key=secret_key_bytes(settings),
        lang=_alert_lang(body, request),
        location=loc,  # in memory only: never stored, queued or logged
    )
    log.info("circle_alert_created", alert_id=str(alert_id), recipients=recipients)
    return AlertOut(alert_id=alert_id, recipients=recipients)


_ALERT_DEPS = [Depends(rate_limit("circle_alert", limit=10, window_s=600))]


@router.post(
    "/alert",
    response_model=AlertOut,
    status_code=202,
    dependencies=_ALERT_DEPS,
    summary='"I need help": neutral alert to accepted contacts, no content, location opt-in.',
)
async def send_alert(
    body: AlertIn,
    request: Request,
    principal: CurrentUser,
    db: DB,
    settings: SettingsDep,
    templates: TemplatesDep,
    channels: ChannelsDep,
    background: BackgroundTasks,
) -> AlertOut:
    return await _send_alert(
        "help", body, request, principal, db, settings, templates, channels, background
    )


@router.post(
    "/duress",
    response_model=AlertOut,
    status_code=202,
    dependencies=_ALERT_DEPS,
    summary="Silent alert after the duress PIN (FR-CIR-4). Response identical to /circle/alert.",
)
async def send_duress_alert(
    body: AlertIn,
    request: Request,
    principal: CurrentUser,
    db: DB,
    settings: SettingsDep,
    templates: TemplatesDep,
    channels: ChannelsDep,
    background: BackgroundTasks,
) -> AlertOut:
    return await _send_alert(
        "duress", body, request, principal, db, settings, templates, channels, background
    )


class DangerProtocolIn(AlertIn):
    text: str | None = Field(
        default=None, max_length=5000, description="Optional message to assess. Not stored."
    )
    send_alert: bool = Field(default=False, description="Her explicit choice to alert the circle")


class DangerProtocolOut(BaseModel):
    level: Literal["none", "concern", "urgent"] | None
    protocol: ProtocolOut
    circle_contacts: int
    suggest_circle_alert: bool
    alert: AlertOut | None
    auto_contacted: Literal[False] = Field(
        default=False, description="Always false: alerts go out only when she sends them"
    )


@router.post(
    "/danger-protocol",
    response_model=DangerProtocolOut,
    dependencies=[Depends(rate_limit("circle_danger", limit=30, window_s=600))],
    summary="Danger Protocol: emergency contacts and a circle alert she can choose to send.",
)
async def danger_protocol(
    body: DangerProtocolIn,
    request: Request,
    principal: CurrentUser,
    db: DB,
    settings: SettingsDep,
    detector: DetectorDep,
    templates: TemplatesDep,
    channels: ChannelsDep,
    background: BackgroundTasks,
) -> DangerProtocolOut:
    lang = _alert_lang(body, request)
    level = None
    a = DangerAssessment("urgent", ("opened_protocol",), True)
    if body.text:
        fast = detector.detect(body.text)
        a = assess_danger(fast.reason_codes, fast.danger)
        level = a.level
    contacts = len(await service.accepted_contacts(db, principal.user_id))
    alert = None
    if body.send_alert:
        alert = await _send_alert(
            "danger", body, request, principal, db, settings, templates, channels, background
        )
    return DangerProtocolOut(
        level=level,
        protocol=build_protocol(a, templates, lang),
        circle_contacts=contacts,
        suggest_circle_alert=contacts > 0 and (a.suggest_circle_alert or level is None),
        alert=alert,
    )


# ---------------------------------------------------------------- take-over


class GrantItemIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    item_id: uuid.UUID
    wrapped_item_key: str = Field(description="Item key sealed to the contact's public key")


class GrantIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    contact_id: uuid.UUID
    items: list[GrantItemIn] = Field(min_length=1, max_length=service.MAX_TAKEOVER_ITEMS)


class RevokeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    contact_id: uuid.UUID
    item_ids: list[uuid.UUID] | None = Field(default=None, description="Omit to revoke everything")

    @field_validator("item_ids")
    @classmethod
    def _not_empty(cls, v: list[uuid.UUID] | None) -> list[uuid.UUID] | None:
        if v is not None and not v:
            raise ValueError("omit item_ids to revoke everything")
        return v


class TakeoverOut(BaseModel):
    contact_id: uuid.UUID
    items: int


@router.post(
    "/takeover/grant",
    response_model=TakeoverOut,
    summary="Let one contact read the items she selects (keys re-wrapped by her client).",
)
async def takeover_grant(body: GrantIn, principal: CurrentUser, db: DB) -> TakeoverOut:
    items = [
        (i.item_id, _b64u(i.wrapped_item_key, "wrapped_item_key", max_len=256)) for i in body.items
    ]
    n = await service.grant_takeover(
        db, user_id=principal.user_id, contact_id=body.contact_id, items=items
    )
    log.info("circle_takeover_granted", items=n)
    return TakeoverOut(contact_id=body.contact_id, items=n)


@router.post(
    "/takeover/revoke",
    response_model=TakeoverOut,
    summary="Revoke take-over for some or all items, effective immediately.",
)
async def takeover_revoke(body: RevokeIn, principal: CurrentUser, db: DB) -> TakeoverOut:
    n = await service.revoke_takeover(
        db, user_id=principal.user_id, contact_id=body.contact_id, item_ids=body.item_ids
    )
    log.info("circle_takeover_revoked", items=n)
    return TakeoverOut(contact_id=body.contact_id, items=n)


class TakeoverItemOut(BaseModel):
    item_id: uuid.UUID
    case_id: uuid.UUID
    seq: int
    captured_at: datetime
    category: str
    severity: str
    mime: str
    size_bytes: int
    item_hash: str
    wrapped_item_key: str = Field(description="Sealed to the contact's public key")
    sender_ct: str | None


@router.get(
    "/takeover/{owner_id}/items",
    response_model=list[TakeoverItemOut],
    summary="Contact view: only the items she selected for this contact.",
)
async def takeover_items(
    owner_id: uuid.UUID, principal: CurrentUser, db: DB
) -> list[TakeoverItemOut]:
    rows = await service.granted_items(db, contact_user_id=principal.user_id, owner_id=owner_id)
    return [
        TakeoverItemOut(
            item_id=i.id,
            case_id=i.case_id,
            seq=i.seq,
            captured_at=i.captured_at,
            category=i.category,
            severity=i.severity,
            mime=i.mime,
            size_bytes=i.size_bytes,
            item_hash=i.item_hash,
            wrapped_item_key=_enc(k),
            sender_ct=_enc(i.sender_ct) if i.sender_ct else None,
        )
        for i, k in rows
    ]


@router.get(
    "/takeover/{owner_id}/items/{item_id}/blob",
    summary="Contact view: ciphertext of one selected item (404 for anything else).",
    responses={200: {"content": {"application/octet-stream": {}}}},
)
async def takeover_blob(
    owner_id: uuid.UUID,
    item_id: uuid.UUID,
    principal: CurrentUser,
    db: DB,
    settings: SettingsDep,
    resources: ResourcesDep,
) -> Response:
    await service.granted_item(
        db, contact_user_id=principal.user_id, owner_id=owner_id, item_id=item_id
    )
    blob = await vault_service.get_item_blob(
        db, resources.s3, settings.s3_bucket, user_id=owner_id, item_id=item_id
    )
    return Response(
        content=blob, media_type="application/octet-stream", headers={"Cache-Control": "no-store"}
    )

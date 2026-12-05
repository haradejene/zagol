"""Tier 2 community rooms with room-scoped aliases and moderator review."""

from __future__ import annotations

import hashlib
import hmac
import uuid
from datetime import datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import delete, exists, or_, select
from sqlalchemy.dialects.postgresql import insert

from app.advocate.audit import audit
from app.auth.deps import DB, SettingsDep
from app.auth.rbac import Principal, require_super_admin, require_verified
from app.auth.tokens import pepper_bytes
from app.core.errors import ProblemError
from app.core.ratelimit import rate_limit
from app.core.settings import Settings
from app.core.time import utcnow
from app.db.models.community import (
    COMMUNITY_MESSAGE_RETENTION_DAYS,
    CommunityMemberAction,
    CommunityMembership,
    CommunityMessage,
    CommunityReport,
)

router = APIRouter(prefix="/community", tags=["community"])

RoomId = Literal["support", "legal_rights", "tech_safety"]
ReportReason = Literal["harassment", "privacy", "unsafe_advice", "other"]
MemberAction = Literal["mute", "block"]
ModerationAction = Literal["dismiss", "remove", "suspend_member"]
RULES_VERSION = "2026-12-05-v1"


class CommunityRoomOut(BaseModel):
    id: RoomId
    title: str
    description: str


ROOMS: tuple[CommunityRoomOut, ...] = (
    CommunityRoomOut(
        id="support",
        title="Peer support",
        description="Share encouragement and practical support.",
    ),
    CommunityRoomOut(
        id="legal_rights",
        title="Legal rights",
        description="Discuss legal information and support options.",
    ),
    CommunityRoomOut(
        id="tech_safety",
        title="Tech safety",
        description="Share safer-device and platform guidance.",
    ),
)

JOINING_RULES = [
    (
        "Use only your room-specific Zagol alias. Do not post real names, phone numbers, "
        "exact locations, or account details."
    ),
    (
        "Messages are readable by other verified members and authorized moderators. "
        "They are not end-to-end encrypted."
    ),
    (
        "Private messages are disabled. Keep conversations in the room and avoid details "
        "that could identify you or another person."
    ),
    (
        "Unreported messages are automatically deleted after 30 days. Reported messages "
        "remain available to moderators until reviewed."
    ),
    (
        "Share support and general guidance, not graphic details or another person's "
        "private information."
    ),
]


class CommunityAccessOut(BaseModel):
    rules_version: str
    rules: list[str]
    joined: bool
    suspended: bool
    rooms: list[CommunityRoomOut]


class CommunityJoinIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rules_version: str = Field(min_length=1, max_length=32)
    accepted: bool


class CommunityJoinOut(BaseModel):
    joined: bool


class CommunityMessageIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    body: str = Field(min_length=1, max_length=2000)

    @field_validator("body")
    @classmethod
    def body_not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Message cannot be blank.")
        return value


class CommunityMessageOut(BaseModel):
    id: uuid.UUID
    room_id: str
    author_alias: str
    body: str | None
    status: str
    is_mine: bool
    created_at: datetime
    expires_at: datetime


class CommunityReportIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: ReportReason


class CommunityReportOut(BaseModel):
    reported: bool


class CommunityActionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool


class CommunityActionOut(BaseModel):
    id: uuid.UUID
    action: str
    member_alias: str


class CommunityActionChangedOut(BaseModel):
    enabled: bool


class CommunityDeletedOut(BaseModel):
    deleted: bool


class ModerationReportOut(BaseModel):
    id: uuid.UUID
    message_id: uuid.UUID
    room_id: str
    reason: str
    message_body: str | None
    author_alias: str
    created_at: datetime


class ModerationResolveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: ModerationAction


class ModerationResolveOut(BaseModel):
    resolved: bool
    action: ModerationAction


Verified = Annotated[Principal, Depends(require_verified)]
Moderator = Annotated[Principal, Depends(require_super_admin)]


async def _active_membership(db: DB, principal: Principal) -> CommunityMembership:
    membership = await db.get(CommunityMembership, principal.user_id)
    if membership is None or membership.rules_version != RULES_VERSION:
        raise ProblemError(403, "community_join_required")
    if membership.status != "active":
        raise ProblemError(403, "community_membership_suspended")
    return membership


def _member_alias(user_id: uuid.UUID, room_id: str, settings: Settings) -> str:
    digest = (
        hmac.new(
            pepper_bytes(settings),
            b"community-alias:" + room_id.encode() + b":" + user_id.bytes,
            hashlib.sha256,
        )
        .hexdigest()[:8]
        .upper()
    )
    return f"Member {digest}"


def _message_out(
    message: CommunityMessage, principal: Principal, settings: Settings
) -> CommunityMessageOut:
    return CommunityMessageOut(
        id=message.id,
        room_id=message.room_id,
        author_alias=_member_alias(message.user_id, message.room_id, settings),
        body=message.body if message.status == "visible" else None,
        status=message.status,
        is_mine=message.user_id == principal.user_id,
        created_at=message.created_at,
        expires_at=message.expires_at,
    )


@router.get(
    "/access",
    response_model=CommunityAccessOut,
    summary="Community rooms and joining rules",
)
async def community_access(principal: Verified, db: DB) -> CommunityAccessOut:
    membership = await db.get(CommunityMembership, principal.user_id)
    return CommunityAccessOut(
        rules_version=RULES_VERSION,
        rules=JOINING_RULES,
        joined=bool(
            membership
            and membership.status == "active"
            and membership.rules_version == RULES_VERSION
        ),
        suspended=bool(membership and membership.status == "suspended"),
        rooms=list(ROOMS),
    )


@router.post(
    "/join",
    response_model=CommunityJoinOut,
    dependencies=[Depends(rate_limit("community_join", limit=10, window_s=600))],
    summary="Accept the current community rules",
)
async def join_community(body: CommunityJoinIn, principal: Verified, db: DB) -> CommunityJoinOut:
    if not body.accepted or body.rules_version != RULES_VERSION:
        raise ProblemError(409, "community_rules_not_accepted")
    membership = await db.get(CommunityMembership, principal.user_id)
    if membership is not None and membership.status == "suspended":
        raise ProblemError(403, "community_membership_suspended")
    if membership is None:
        membership = CommunityMembership(
            user_id=principal.user_id,
            rules_version=RULES_VERSION,
            status="active",
        )
        db.add(membership)
    else:
        membership.rules_version = RULES_VERSION
    return CommunityJoinOut(joined=True)


@router.get(
    "/rooms/{room_id}/messages",
    response_model=list[CommunityMessageOut],
    summary="Read the latest room messages",
)
async def list_messages(
    room_id: RoomId,
    principal: Verified,
    db: DB,
    settings: SettingsDep,
    limit: int = Query(default=50, ge=1, le=100),
    before: datetime | None = None,
) -> list[CommunityMessageOut]:
    await _active_membership(db, principal)
    hidden_users = select(CommunityMemberAction.target_user_id).where(
        CommunityMemberAction.owner_id == principal.user_id,
        CommunityMemberAction.room_id == room_id,
    )
    pending_report = exists().where(
        CommunityReport.message_id == CommunityMessage.id,
        CommunityReport.status == "pending",
    )
    query = select(CommunityMessage).where(
        CommunityMessage.room_id == room_id,
        ~CommunityMessage.user_id.in_(hidden_users),
        or_(CommunityMessage.expires_at > utcnow(), pending_report),
    )
    if before is not None:
        query = query.where(CommunityMessage.created_at < before)
    rows = list(await db.scalars(query.order_by(CommunityMessage.created_at.desc()).limit(limit)))
    rows.reverse()
    return [_message_out(row, principal, settings) for row in rows]


@router.post(
    "/rooms/{room_id}/messages",
    response_model=CommunityMessageOut,
    dependencies=[Depends(rate_limit("community_message", limit=20, window_s=60))],
    summary="Send a room message",
)
async def send_message(
    room_id: RoomId,
    body: CommunityMessageIn,
    principal: Verified,
    db: DB,
    settings: SettingsDep,
) -> CommunityMessageOut:
    await _active_membership(db, principal)
    now = utcnow()
    message = CommunityMessage(
        id=uuid.uuid4(),
        user_id=principal.user_id,
        room_id=room_id,
        body=body.body,
        status="visible",
        created_at=now,
        expires_at=now + timedelta(days=COMMUNITY_MESSAGE_RETENTION_DAYS),
    )
    db.add(message)
    await db.flush()
    return _message_out(message, principal, settings)


@router.delete(
    "/messages/{message_id}",
    response_model=CommunityDeletedOut,
    summary="Delete one of your messages",
)
async def delete_message(message_id: uuid.UUID, principal: Verified, db: DB) -> CommunityDeletedOut:
    await _active_membership(db, principal)
    message = await db.get(CommunityMessage, message_id)
    if message is None or message.user_id != principal.user_id:
        raise ProblemError(404, "community_message_not_found")
    pending_report = await db.scalar(
        select(CommunityReport.id).where(
            CommunityReport.message_id == message.id,
            CommunityReport.status == "pending",
        )
    )
    message.status = "deleted"
    if pending_report is None:
        message.body = None
    return CommunityDeletedOut(deleted=True)


@router.post(
    "/messages/{message_id}/reports",
    response_model=CommunityReportOut,
    dependencies=[Depends(rate_limit("community_report", limit=5, window_s=600))],
    summary="Report a message for moderator review",
)
async def report_message(
    message_id: uuid.UUID, body: CommunityReportIn, principal: Verified, db: DB
) -> CommunityReportOut:
    await _active_membership(db, principal)
    message = await db.get(CommunityMessage, message_id)
    if message is None or message.user_id == principal.user_id:
        raise ProblemError(404, "community_message_not_found")
    created = await db.scalar(
        insert(CommunityReport)
        .values(
            id=uuid.uuid4(),
            message_id=message.id,
            reporter_id=principal.user_id,
            reason=body.reason,
            status="pending",
            created_at=utcnow(),
        )
        .on_conflict_do_nothing(
            index_elements=[CommunityReport.message_id, CommunityReport.reporter_id]
        )
        .returning(CommunityReport.id)
    )
    if created is None:
        raise ProblemError(409, "community_already_reported")
    return CommunityReportOut(reported=True)


@router.post(
    "/messages/{message_id}/actions/{action}",
    response_model=CommunityActionChangedOut,
    summary="Mute or block a member in this room",
)
async def change_member_action(
    message_id: uuid.UUID,
    action: MemberAction,
    body: CommunityActionIn,
    principal: Verified,
    db: DB,
) -> CommunityActionChangedOut:
    await _active_membership(db, principal)
    message = await db.get(CommunityMessage, message_id)
    if message is None or message.user_id == principal.user_id:
        raise ProblemError(404, "community_message_not_found")
    query = select(CommunityMemberAction).where(
        CommunityMemberAction.owner_id == principal.user_id,
        CommunityMemberAction.target_user_id == message.user_id,
        CommunityMemberAction.room_id == message.room_id,
        CommunityMemberAction.action == action,
    )
    existing = await db.scalar(query)
    if body.enabled and existing is None:
        db.add(
            CommunityMemberAction(
                id=uuid.uuid4(),
                owner_id=principal.user_id,
                target_user_id=message.user_id,
                room_id=message.room_id,
                action=action,
            )
        )
    elif not body.enabled and existing is not None:
        await db.delete(existing)
    return CommunityActionChangedOut(enabled=body.enabled)


@router.get(
    "/rooms/{room_id}/actions",
    response_model=list[CommunityActionOut],
    summary="List your muted and blocked members in a room",
)
async def list_member_actions(
    room_id: RoomId, principal: Verified, db: DB, settings: SettingsDep
) -> list[CommunityActionOut]:
    await _active_membership(db, principal)
    actions = await db.scalars(
        select(CommunityMemberAction)
        .where(
            CommunityMemberAction.owner_id == principal.user_id,
            CommunityMemberAction.room_id == room_id,
        )
        .order_by(CommunityMemberAction.created_at.desc())
    )
    return [
        CommunityActionOut(
            id=action.id,
            action=action.action,
            member_alias=_member_alias(action.target_user_id, room_id, settings),
        )
        for action in actions
    ]


@router.delete(
    "/actions/{action_id}",
    response_model=CommunityDeletedOut,
    summary="Unmute or unblock a member",
)
async def delete_member_action(
    action_id: uuid.UUID, principal: Verified, db: DB
) -> CommunityDeletedOut:
    await _active_membership(db, principal)
    result = await db.execute(
        delete(CommunityMemberAction).where(
            CommunityMemberAction.id == action_id,
            CommunityMemberAction.owner_id == principal.user_id,
        )
    )
    if not getattr(result, "rowcount", 0):
        raise ProblemError(404, "community_action_not_found")
    return CommunityDeletedOut(deleted=True)


@router.get(
    "/moderation/reports",
    response_model=list[ModerationReportOut],
    summary="List pending community reports (moderators only)",
)
async def moderation_reports(
    principal: Moderator,
    db: DB,
    settings: SettingsDep,
    limit: int = Query(default=50, ge=1, le=100),
) -> list[ModerationReportOut]:
    rows = await db.execute(
        select(CommunityReport, CommunityMessage)
        .join(CommunityMessage, CommunityMessage.id == CommunityReport.message_id)
        .where(CommunityReport.status == "pending")
        .order_by(CommunityReport.created_at.asc())
        .limit(limit)
    )
    return [
        ModerationReportOut(
            id=report.id,
            message_id=message.id,
            room_id=message.room_id,
            reason=report.reason,
            message_body=message.body,
            author_alias=_member_alias(message.user_id, message.room_id, settings),
            created_at=report.created_at,
        )
        for report, message in rows
    ]


@router.post(
    "/moderation/reports/{report_id}/resolve",
    response_model=ModerationResolveOut,
    dependencies=[Depends(rate_limit("community_moderation", limit=30, window_s=600))],
    summary="Resolve a report by dismissing, removing content, or suspending its author",
)
async def resolve_report(
    report_id: uuid.UUID,
    body: ModerationResolveIn,
    principal: Moderator,
    db: DB,
) -> ModerationResolveOut:
    report = await db.get(CommunityReport, report_id)
    if report is None:
        raise ProblemError(404, "community_report_not_found")
    if report.status != "pending":
        raise ProblemError(409, "community_report_already_reviewed")
    message = await db.get(CommunityMessage, report.message_id)
    if message is None:
        raise ProblemError(404, "community_message_not_found")

    now = utcnow()
    report.status = {
        "dismiss": "dismissed",
        "remove": "removed",
        "suspend_member": "member_suspended",
    }[body.action]
    report.reviewed_at = now
    report.reviewed_by = principal.user_id

    if body.action == "dismiss":
        if message.status == "deleted":
            message.body = None
    else:
        message.status = "removed"
        message.body = None
        message.removed_at = now
        if body.action == "suspend_member":
            membership = await db.get(CommunityMembership, message.user_id)
            if membership is not None:
                membership.status = "suspended"
                membership.suspended_at = now
                membership.suspended_by = principal.user_id

    await audit(
        db,
        actor_kind="superadmin",
        actor_id=principal.user_id,
        action="community.report.reviewed",
        target_kind="community_report",
        target_id=report.id,
        outcome=body.action,
    )
    return ModerationResolveOut(resolved=True, action=body.action)

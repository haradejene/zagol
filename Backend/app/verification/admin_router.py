"""Admin and partner-org Tier 2 verification routes (FR-REG-5a, FR-REG-9..10, FR-ADM-1..2).

- Partner org members (`require_org_role()`, active org + fresh MFA) issue one-time QR tokens at
  `POST /api/v1/admin/orgs/{org_id}/verification/qr-tokens`.
- Verification admins (`require_verification_admin`: super admin or active org manager + fresh MFA)
  inspect the review queue, view ID/selfie images via ephemeral signed URLs (no download, every
  view audited), approve/reject with immediate image deletion, and revoke accounts after reports.
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response

from app.advocate.audit import ActorKind, audit
from app.ai.router import TemplatesDep
from app.auth.deps import DB, SettingsDep, get_resources
from app.auth.rbac import Principal, require_org_role, require_verification_admin
from app.auth.tokens import secret_key_bytes
from app.core.i18n import negotiate
from app.core.logging import get_logger
from app.core.resources import Resources
from app.core.time import utcnow
from app.db.models import VerificationRecord
from app.verification import service
from app.verification.schemas import (
    AdminDecisionIn,
    AdminDecisionOut,
    AdminQueueItemOut,
    OcrFieldsOut,
    QrTokenCreateIn,
    QrTokenOut,
    RevokeUserIn,
    RevokeUserOut,
)
from app.verification.storage import ImageKind, sign_image_url

log = get_logger(__name__)
router = APIRouter(prefix="/admin", tags=["admin-verification"])

ResourcesDep = Annotated[Resources, Depends(get_resources)]
OrgMemberDep = Annotated[Principal, Depends(require_org_role())]
VerificationAdminDep = Annotated[Principal, Depends(require_verification_admin)]


def _admin_actor(p: Principal) -> ActorKind:
    return "superadmin" if p.roles.super_admin else "admin"


def _org_actor(p: Principal, org_id: uuid.UUID) -> ActorKind:
    if p.roles.org_roles.get(org_id) == "manager":
        return "admin"
    return "advocate"


def _queue_item(
    r: VerificationRecord,
    *,
    viewer_id: uuid.UUID,
    signed_ttl_s: int,
    secret_key: bytes,
) -> AdminQueueItemOut:
    now = utcnow()
    urls_exp = now + timedelta(seconds=signed_ttl_s)
    id_url = (
        sign_image_url(
            verification_id=r.id,
            kind="id",
            viewer_id=viewer_id,
            expires_at=urls_exp,
            secret_key=secret_key,
        )
        if r.id_image_key
        else None
    )
    selfie_url = (
        sign_image_url(
            verification_id=r.id,
            kind="selfie",
            viewer_id=viewer_id,
            expires_at=urls_exp,
            secret_key=secret_key,
        )
        if r.selfie_image_key
        else None
    )
    ocr = None
    if r.ocr_fields:
        ocr = OcrFieldsOut(
            full_name=str(r.ocr_fields.get("full_name", "")),
            date_of_birth=str(r.ocr_fields.get("date_of_birth", "")),
            sex=str(r.ocr_fields.get("sex", "")),
        )
    return AdminQueueItemOut(
        id=r.id,
        user_id=r.user_id,
        status=r.status,
        provider=r.provider,
        simulated=r.simulated,
        sex_field=r.sex_field,
        ocr_fields=ocr,
        match_score=r.match_score,
        liveness_passed=r.liveness_passed,
        created_at=r.created_at,
        images_expires_at=r.images_expires_at,
        id_image_url=id_url,
        selfie_image_url=selfie_url,
        urls_expire_at=urls_exp if (id_url or selfie_url) else None,
    )


# ---------------------------------------------------------------- partner org QR token (FR-REG-5a)


@router.post(
    "/orgs/{org_id}/verification/qr-tokens",
    response_model=QrTokenOut,
    status_code=201,
    summary="Issue a one-time Tier 2 verification QR token (partner org member, FR-REG-5a, 11)",
)
async def create_qr_token(
    org_id: uuid.UUID,
    body: QrTokenCreateIn,
    principal: OrgMemberDep,
    db: DB,
    settings: SettingsDep,
) -> QrTokenOut:
    issued = await service.create_partner_qr_token(
        db,
        org_id=org_id,
        created_by=principal.user_id,
        pathway=body.pathway,
        ttl_minutes=body.ttl_minutes,
        secret_key=secret_key_bytes(settings),
    )
    await audit(
        db,
        actor_kind=_org_actor(principal, org_id),
        actor_id=principal.user_id,
        action="verification.qr.created",
        org_id=org_id,
        target_kind="partner_qr_token",
        target_id=issued.row.id,
        pathway=body.pathway,
    )
    return QrTokenOut(
        id=issued.row.id,
        org_id=org_id,
        token=issued.raw_token,
        qr_uri=f"zagol://verify/qr?token={issued.raw_token}",
        pathway=body.pathway,
        expires_at=issued.row.expires_at,
    )


# ---------------------------------------------------------------- review queue (FR-ADM-1, FR-ADM-2)


@router.get(
    "/verification/queue",
    response_model=list[AdminQueueItemOut],
    summary="Tier 2 ID+liveness review queue with ephemeral signed image URLs (FR-ADM-1, 2)",
)
async def review_queue(
    principal: VerificationAdminDep,
    db: DB,
    settings: SettingsDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[AdminQueueItemOut]:
    rows = await service.list_review_queue(db, limit=limit)
    await audit(
        db,
        actor_kind=_admin_actor(principal),
        actor_id=principal.user_id,
        action="verification.queue.read",
        count=len(rows),
    )
    key = secret_key_bytes(settings)
    return [
        _queue_item(
            r,
            viewer_id=principal.user_id,
            signed_ttl_s=settings.verification_signed_url_ttl_s,
            secret_key=key,
        )
        for r in rows
    ]


@router.get(
    "/verification/{verification_id}",
    response_model=AdminQueueItemOut,
    summary="Inspect one Tier 2 request with fresh ephemeral signed image URLs (audited)",
)
async def review_detail(
    verification_id: uuid.UUID,
    principal: VerificationAdminDep,
    db: DB,
    settings: SettingsDep,
) -> AdminQueueItemOut:
    record = await service.get_review_record(db, verification_id)
    await audit(
        db,
        actor_kind=_admin_actor(principal),
        actor_id=principal.user_id,
        action="verification.request.read",
        target_kind="verification_record",
        target_id=record.id,
        status=record.status,
    )
    return _queue_item(
        record,
        viewer_id=principal.user_id,
        signed_ttl_s=settings.verification_signed_url_ttl_s,
        secret_key=secret_key_bytes(settings),
    )


@router.get(
    "/verification/{verification_id}/images/{kind}",
    summary="Ephemeral signed inline view of an ID/selfie image (no download; audited)",
    responses={200: {"content": {"image/png": {}}}},
)
async def view_verification_image(
    verification_id: uuid.UUID,
    kind: ImageKind,
    exp: Annotated[int, Query(ge=0)],
    sig: Annotated[str, Query(min_length=16, max_length=128)],
    principal: VerificationAdminDep,
    db: DB,
    settings: SettingsDep,
    resources: ResourcesDep,
) -> Response:
    png_bytes, record = await service.load_signed_review_image(
        db,
        verification_id=verification_id,
        kind=kind,
        viewer_id=principal.user_id,
        exp_ts=exp,
        sig=sig,
        s3=resources.s3,
        settings=settings,
        secret_key=secret_key_bytes(settings),
    )
    await audit(
        db,
        actor_kind=_admin_actor(principal),
        actor_id=principal.user_id,
        action="verification.image.viewed",
        target_kind="verification_record",
        target_id=record.id,
        image_kind=kind,
    )
    log.info("verification_image_viewed", image_kind=kind)
    return Response(
        content=png_bytes,
        media_type="image/png",
        headers={
            "Content-Disposition": "inline",
            "Cache-Control": "no-store, no-cache, must-revalidate, private",
            "Pragma": "no-cache",
            "X-Content-Type-Options": "nosniff",
            "X-Download-Options": "noopen",
            "Content-Security-Policy": "default-src 'none'",
        },
    )


@router.post(
    "/verification/{verification_id}/decision",
    response_model=AdminDecisionOut,
    summary="Approve or reject a queued Tier 2 request (deletes ID & selfie images immediately)",
)
async def decide(
    verification_id: uuid.UUID,
    body: AdminDecisionIn,
    principal: VerificationAdminDep,
    db: DB,
    settings: SettingsDep,
    resources: ResourcesDep,
    templates: TemplatesDep,
) -> AdminDecisionOut:
    record, user = await service.decide_verification(
        db,
        verification_id=verification_id,
        reviewer_id=principal.user_id,
        decision=body.decision,
        reason_code=body.reason_code,
        s3=resources.s3,
        id_bucket=settings.s3_id_bucket,
    )
    action = (
        "verification.decision.approved"
        if record.status == "approved"
        else "verification.decision.rejected"
    )
    await audit(
        db,
        actor_kind=_admin_actor(principal),
        actor_id=principal.user_id,
        action=action,
        target_kind="verification_record",
        target_id=record.id,
        status=record.status,
        reason_code=record.reason_code,
    )
    log.info("verification_decision", status=record.status, reason_code=record.reason_code)
    retry = None
    if record.retry_guidance_key:
        retry = templates.get(
            "verification", record.retry_guidance_key, negotiate(user.language)
        ).text
    decided_at = record.decided_at or utcnow()
    return AdminDecisionOut(
        id=record.id,
        user_id=record.user_id,
        status=record.status,
        reason_code=record.reason_code,
        retry_guidance=retry,
        reviewer_id=principal.user_id,
        decided_at=decided_at,
        images_deleted_at=record.images_deleted_at,
        user_tier=user.tier,
    )


@router.post(
    "/verification/users/{user_id}/revoke",
    response_model=RevokeUserOut,
    summary="Revoke Tier 2 verification (and optionally suspend account) after reports (FR-REG-10)",
)
async def revoke_user(
    user_id: uuid.UUID,
    body: RevokeUserIn,
    principal: VerificationAdminDep,
    db: DB,
    settings: SettingsDep,
    resources: ResourcesDep,
) -> RevokeUserOut:
    now = utcnow()
    user = await service.revoke_user_verification(
        db,
        user_id=user_id,
        reviewer_id=principal.user_id,
        reason_code=body.reason_code,
        suspend_account=body.suspend_account,
        s3=resources.s3,
        id_bucket=settings.s3_id_bucket,
        now=now,
    )
    await audit(
        db,
        actor_kind=_admin_actor(principal),
        actor_id=principal.user_id,
        action="verification.account.revoked",
        target_kind="user",
        target_id=user.id,
        reason_code=body.reason_code,
        status=user.status,
    )
    return RevokeUserOut(
        user_id=user.id,
        tier=user.tier,
        account_status=user.status,
        reason_code=body.reason_code,
        revoked_at=now,
    )

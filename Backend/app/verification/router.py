"""User-facing Tier 2 verification routes (`/api/v1/verification/*`, SRS 4.3 FR-REG-5..11).

Routes:
- (a) Partner-issued one-time QR token (`POST /verification/qr/redeem`)
- (b) Vouching by two verified members (`POST /verification/vouch/request`, `/verification/vouch`)
- (c) ID + liveness (`POST /verification/id/challenge`, `POST /verification/id/submit`)
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile

from app.advocate.audit import audit
from app.ai.router import TemplatesDep
from app.auth.deps import DB, SettingsDep, get_resources
from app.auth.rbac import CurrentUser, MaybePrincipal, Principal, require_verified
from app.auth.tokens import secret_key_bytes
from app.core.errors import ProblemError
from app.core.i18n import Lang, TemplateCatalog, negotiate
from app.core.logging import get_logger
from app.core.ratelimit import rate_limit
from app.core.resources import Resources
from app.core.time import utcnow
from app.db.models import VerificationRecord
from app.verification import service
from app.verification.provider import SIMULATED_NOTICE, CaptureSource, VerificationProvider
from app.verification.schemas import (
    ConsentInfoOut,
    IdChallengeIn,
    IdChallengeOut,
    IdSubmitOut,
    QrPathway,
    QrRedeemIn,
    QrRedeemOut,
    VerificationRecordSummary,
    VerificationStatusOut,
    VouchCastIn,
    VouchCastOut,
    VouchRequestIn,
    VouchRequestOut,
)

log = get_logger(__name__)
router = APIRouter(prefix="/verification", tags=["verification"])

ResourcesDep = Annotated[Resources, Depends(get_resources)]
VerifiedUser = Annotated[object, Depends(require_verified)]


def get_verification_provider(request: Request) -> VerificationProvider:
    provider: VerificationProvider = request.app.state.verification_provider
    return provider


ProviderDep = Annotated[VerificationProvider, Depends(get_verification_provider)]


def _lang(request: Request, principal: MaybePrincipal | CurrentUser = None) -> Lang:
    if principal is not None:
        return negotiate(principal.language, request.headers.get("accept-language"))
    return negotiate(None, request.headers.get("accept-language"))


def _retry_text(templates: TemplateCatalog, key: str | None, lang: Lang) -> str | None:
    if not key:
        return None
    return templates.get("verification", key, lang).text


def _summary(
    r: VerificationRecord, templates: TemplateCatalog, lang: Lang
) -> VerificationRecordSummary:
    return VerificationRecordSummary(
        id=r.id,
        route=r.route,
        status=r.status,
        pathway=r.pathway,
        simulated=r.simulated,
        match_score=r.match_score,
        reason_code=r.reason_code,
        retry_guidance=_retry_text(templates, r.retry_guidance_key, lang),
        created_at=r.created_at,
        decided_at=r.decided_at,
        images_expires_at=r.images_expires_at,
        images_deleted_at=r.images_deleted_at,
    )


@router.get(
    "/consent-info",
    response_model=ConsentInfoOut,
    summary="Tier 2 consent disclosure (FR-REG-8): what is collected, why, and retention TTL",
)
async def consent_info(
    request: Request,
    principal: MaybePrincipal,
    settings: SettingsDep,
    templates: TemplatesDep,
    provider: ProviderDep,
) -> ConsentInfoOut:
    lang = _lang(request, principal)
    ttl_h = service.effective_ttl_hours(settings.id_image_ttl_hours)
    return ConsentInfoOut(
        what_collected=templates.get("verification", "consent_what_collected", lang).text,
        why=templates.get("verification", "consent_why", lang).text,
        retention=templates.get("verification", "consent_retention", lang, hours=ttl_h).text,
        retention_hours=ttl_h,
        max_retention_hours=service.MAX_ID_IMAGE_TTL_HOURS,
        routes=["partner_qr", "vouch", "id_liveness"],
        simulated=provider.is_simulated,
        provider_name=provider.name,
        provider_notice=(
            templates.get("verification", "simulated_notice", lang).text
            if provider.is_simulated
            else SIMULATED_NOTICE
        ),
        gender_policy=templates.get("verification", "gender_policy", lang).text,
        minor_guidance=templates.get("verification", "minor_guidance", lang).text,
    )


@router.get(
    "/status",
    response_model=VerificationStatusOut,
    summary="Current verification tier and recent attempts",
)
async def status(
    request: Request,
    principal: CurrentUser,
    db: DB,
    templates: TemplatesDep,
) -> VerificationStatusOut:
    lang = _lang(request, principal)
    user, records, pending_vouches = await service.user_status(db, principal.user_id)
    return VerificationStatusOut(
        tier=user.tier,
        records=[_summary(r, templates, lang) for r in records],
        pending_vouches_received=pending_vouches,
        pending_vouches_required=service.VOUCHES_REQUIRED if pending_vouches is not None else None,
    )


# ---------------------------------------------------------------- route (a): partner QR


@router.post(
    "/qr/redeem",
    response_model=QrRedeemOut,
    dependencies=[Depends(rate_limit("verify_qr_redeem", limit=10, window_s=600))],
    summary="Redeem a partner-issued one-time QR token to become Tier 2 (FR-REG-5a, FR-REG-11)",
)
async def redeem_qr(
    body: QrRedeemIn,
    request: Request,
    principal: CurrentUser,
    db: DB,
    settings: SettingsDep,
    templates: TemplatesDep,
) -> QrRedeemOut:
    lang = _lang(request, principal)
    record, user = await service.redeem_qr_token(
        db,
        user_id=principal.user_id,
        raw_token=body.token,
        secret_key=secret_key_bytes(settings),
    )
    pathway: QrPathway = record.pathway or "standard"  # type: ignore[assignment]
    await audit(
        db,
        actor_kind="user",
        actor_id=principal.user_id,
        action="verification.qr.redeemed",
        org_id=record.org_id,
        target_kind="verification_record",
        target_id=record.id,
        route="partner_qr",
        pathway=pathway,
    )
    log.info("verification_qr_redeemed", pathway=pathway)
    decided_at = record.decided_at or utcnow()
    return QrRedeemOut(
        verification_id=record.id,
        tier=user.tier,
        status=record.status,
        pathway=pathway,
        decided_at=decided_at,
        message=templates.get("verification", "status.approved", lang).text,
    )


# ---------------------------------------------------------------- route (b): vouching


@router.post(
    "/vouch/request",
    response_model=VouchRequestOut,
    status_code=201,
    dependencies=[Depends(rate_limit("verify_vouch_req", limit=5, window_s=3600))],
    summary="Start a vouch request; share the returned code with two Tier 2 members (FR-REG-5b)",
)
async def request_vouch(
    body: VouchRequestIn,
    request: Request,
    principal: CurrentUser,
    db: DB,
    settings: SettingsDep,
    templates: TemplatesDep,
) -> VouchRequestOut:
    del body
    lang = _lang(request, principal)
    issued = await service.create_vouch_request(
        db, user_id=principal.user_id, secret_key=secret_key_bytes(settings)
    )
    await audit(
        db,
        actor_kind="user",
        actor_id=principal.user_id,
        action="verification.vouch.requested",
        target_kind="verification_record",
        target_id=issued.record.id,
        route="vouch",
    )
    expires_at = issued.record.expires_at or utcnow()
    return VouchRequestOut(
        verification_id=issued.record.id,
        vouch_code=issued.vouch_code,
        expires_at=expires_at,
        vouches_received=issued.vouches_received,
        vouches_required=service.VOUCHES_REQUIRED,
        message=templates.get(
            "verification",
            "status.pending_vouch",
            lang,
            received=issued.vouches_received,
            required=service.VOUCHES_REQUIRED,
        ).text,
    )


@router.post(
    "/vouch",
    response_model=VouchCastOut,
    dependencies=[Depends(rate_limit("verify_vouch_cast", limit=20, window_s=3600))],
    summary="Vouch for a Tier 1 member (requires Tier 2; two distinct members promote her)",
)
async def cast_vouch(
    body: VouchCastIn,
    db: DB,
    settings: SettingsDep,
    voucher: Annotated[Principal, Depends(require_verified)],
) -> VouchCastOut:
    res = await service.cast_vouch(
        db,
        voucher_user_id=voucher.user_id,
        vouch_code=body.vouch_code,
        secret_key=secret_key_bytes(settings),
    )
    await audit(
        db,
        actor_kind="user",
        actor_id=voucher.user_id,
        action="verification.vouch.cast",
        target_kind="verification_record",
        target_id=res.record.id,
        route="vouch",
        vouches=res.vouches_received,
        outcome="approved" if res.promoted_to_tier2 else "pending",
    )
    log.info(
        "verification_vouch_cast",
        vouches=res.vouches_received,
        promoted=res.promoted_to_tier2,
    )
    return VouchCastOut(
        verification_id=res.record.id,
        status=res.record.status,
        vouches_received=res.vouches_received,
        vouches_required=service.VOUCHES_REQUIRED,
        promoted_to_tier2=res.promoted_to_tier2,
    )


# ---------------------------------------------------------------- route (c): ID + liveness


@router.post(
    "/id/challenge",
    response_model=IdChallengeOut,
    status_code=201,
    dependencies=[Depends(rate_limit("verify_id_challenge", limit=10, window_s=3600))],
    summary="Start ID + liveness verification and receive a random liveness action (FR-REG-6, 8)",
)
async def start_id_challenge(
    body: IdChallengeIn,
    request: Request,
    principal: CurrentUser,
    db: DB,
    templates: TemplatesDep,
    provider: ProviderDep,
) -> IdChallengeOut:
    del body
    lang = _lang(request, principal)
    record = await service.create_id_challenge(db, user_id=principal.user_id, provider=provider)
    await audit(
        db,
        actor_kind="user",
        actor_id=principal.user_id,
        action="verification.id.challenge_created",
        target_kind="verification_record",
        target_id=record.id,
        route="id_liveness",
        simulated=provider.is_simulated,
    )
    fixtures: list[str] = []
    if provider.is_simulated and hasattr(provider, "fixture_ids"):
        fixtures = list(provider.fixture_ids())
    liveness_action = record.liveness_challenge or ""
    expires_at = record.expires_at or utcnow()
    return IdChallengeOut(
        verification_id=record.id,
        liveness_action=liveness_action,
        instructions=templates.get(
            "verification", "liveness_prompt", lang, action=liveness_action
        ).text,
        expires_at=expires_at,
        simulated=provider.is_simulated,
        provider_name=provider.name,
        provider_notice=(
            templates.get("verification", "simulated_notice", lang).text
            if provider.is_simulated
            else SIMULATED_NOTICE
        ),
        gender_policy=templates.get("verification", "gender_policy", lang).text,
        available_synthetic_fixtures=fixtures,
    )


@router.post(
    "/id/submit",
    response_model=IdSubmitOut,
    dependencies=[Depends(rate_limit("verify_id_submit", limit=10, window_s=3600))],
    summary=(
        "Submit ID + live selfie images (isolated bucket, EXIF stripped, deleted at decision; "
        "SimulatedProvider by default)"
    ),
)
async def submit_id_verification(
    request: Request,
    principal: CurrentUser,
    db: DB,
    settings: SettingsDep,
    resources: ResourcesDep,
    templates: TemplatesDep,
    provider: ProviderDep,
    verification_id: Annotated[uuid.UUID, Form()],
    consent: Annotated[bool, Form()],
    liveness_action_performed: Annotated[str, Form(min_length=1, max_length=32)],
    id_image: Annotated[UploadFile, File()],
    selfie_image: Annotated[UploadFile, File()],
    capture_source: Annotated[CaptureSource, Form()] = "live_camera",
    fixture_id: Annotated[str | None, Form(max_length=64)] = None,
) -> IdSubmitOut:
    if not consent:
        raise ProblemError(403, "consent_required", extra={"purpose": "id_verification"})
    lang = _lang(request, principal)
    id_bytes = await id_image.read(settings.verification_id_max_bytes + 1)
    selfie_bytes = await selfie_image.read(settings.verification_id_max_bytes + 1)

    record, user = await service.submit_id_verification(
        db,
        user_id=principal.user_id,
        verification_id=verification_id,
        id_image_bytes=id_bytes,
        id_content_type=id_image.content_type,
        selfie_image_bytes=selfie_bytes,
        selfie_content_type=selfie_image.content_type,
        liveness_action_performed=liveness_action_performed,
        capture_source=capture_source,
        fixture_id=fixture_id if provider.is_simulated else None,
        provider=provider,
        s3=resources.s3,
        settings=settings,
        secret_key=secret_key_bytes(settings),
    )

    await audit(
        db,
        actor_kind="user",
        actor_id=principal.user_id,
        action=f"verification.id.{record.status}",
        target_kind="verification_record",
        target_id=record.id,
        route="id_liveness",
        status=record.status,
        reason_code=record.reason_code,
        simulated=record.simulated,
    )
    log.info(
        "verification_id_submitted",
        status=record.status,
        simulated=record.simulated,
        reason_code=record.reason_code,
    )

    ttl_h = service.effective_ttl_hours(settings.id_image_ttl_hours)
    retry = _retry_text(templates, record.retry_guidance_key, lang)
    if record.status == "approved":
        msg = templates.get("verification", "status.approved", lang).text
    elif record.status == "in_review":
        msg = templates.get("verification", "status.in_review", lang, hours=ttl_h).text
    else:
        msg = retry or templates.get("verification", "retry.admin_rejected", lang).text

    return IdSubmitOut(
        verification_id=record.id,
        tier=user.tier,
        status=record.status,
        simulated=record.simulated,
        provider_name=record.provider or provider.name,
        match_score=record.match_score,
        reason_code=record.reason_code,
        retry_guidance=retry,
        images_stored=record.status == "in_review",
        images_deleted_at=record.images_deleted_at,
        images_expires_at=record.images_expires_at,
        message=msg,
    )

"""Tier 2 verification service (SRS 4.3 FR-REG-5..11, FR-ADM-1..2, NFR-SEC-3).

All Tier 2 promotions pass through `_promote_to_tier_2`, which is invoked ONLY by:
1. `redeem_qr_token` (partner-issued one-time QR token)
2. `cast_vouch` (two distinct verified Tier 2 members vouch)
3. `submit_id_verification` (clear adult female live match from VerificationProvider)
4. `decide_verification` (admin approval from the review queue)
"""

from __future__ import annotations

import base64
import hashlib
import secrets
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING, Final

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.ocr import validate_and_strip_image
from app.auth import consent as consent_svc
from app.auth.tokens import token_hash
from app.core.errors import ProblemError
from app.core.ids import new_id
from app.core.settings import Settings
from app.core.time import utcnow
from app.db.models import (
    Organization,
    PartnerQrToken,
    Session,
    User,
    VerificationRecord,
    VerificationVouch,
)
from app.verification.provider import LIVENESS_ACTIONS, CaptureSource, VerificationProvider
from app.verification.storage import (
    ImageKind,
    delete_verification_images,
    id_bucket_box,
    load_verification_image,
    purge_expired_bucket_objects,
    store_verification_images,
    verify_image_signature,
)

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client

MAX_ID_IMAGE_TTL_HOURS: Final = 168  # 7 days hard cap (FR-REG-7)
VOUCHES_REQUIRED: Final = 2
VOUCH_TTL_DAYS: Final = 7
CHALLENGE_TTL_MINUTES: Final = 15

RETRY_KEY_MAP: Final[dict[str, str]] = {
    "unclear_photo": "retry.unclear_photo",
    "low_match_score": "retry.low_match_score",
    "liveness_failed": "retry.liveness_failed",
    "prerecorded_selfie_rejected": "retry.prerecorded_selfie_rejected",
    "sex_field_not_female": "retry.sex_field_not_female",
    "minor_use_partner_path": "retry.minor_use_partner_path",
    "admin_rejected": "retry.admin_rejected",
    "verification_expired": "retry.verification_expired",
    "revoked": "retry.revoked",
}


def effective_ttl_hours(configured: int) -> int:
    """Enforce FR-REG-7: default 24 h, never more than 7 days (168 h)."""
    return max(1, min(configured, MAX_ID_IMAGE_TTL_HOURS))


def retry_key_for(reason_code: str | None) -> str | None:
    if not reason_code:
        return None
    return RETRY_KEY_MAP.get(reason_code, "retry.admin_rejected")


def _is_minor(dob: date, today: date) -> bool:
    age = today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))
    return age < 18


def _qr_hash(secret_key: bytes, token: str) -> bytes:
    return token_hash(secret_key, "partner_qr:" + token)


def _vouch_hash(secret_key: bytes, code: str) -> bytes:
    return token_hash(secret_key, "vouch_code:" + code.strip())


async def _promote_to_tier_2(db: AsyncSession, user_id: uuid.UUID) -> User:
    """Only approved verification routes may promote a user to Tier 2."""
    user = await db.get(User, user_id, with_for_update=True)
    if user is None:
        raise ProblemError(404, "user_not_found")
    if user.status != "active":
        raise ProblemError(403, "account_locked")
    user.tier = 2
    await db.flush()
    return user


async def _delete_record_images(
    record: VerificationRecord,
    *,
    s3: S3Client,
    id_bucket: str,
    now: datetime,
) -> int:
    """Delete ID & selfie objects from the isolated bucket and clear ephemeral DB fields."""
    removed = await delete_verification_images(
        s3,
        id_bucket=id_bucket,
        keys=(record.id_image_key, record.selfie_image_key),
    )
    record.id_image_key = None
    record.selfie_image_key = None
    record.images_expires_at = None
    record.ocr_fields = None
    record.images_deleted_at = now
    return removed


# ---------------------------------------------------------------- route (a): partner QR


@dataclass(frozen=True, slots=True)
class IssuedQrToken:
    row: PartnerQrToken
    raw_token: str


async def create_partner_qr_token(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    created_by: uuid.UUID,
    pathway: str,
    ttl_minutes: int,
    secret_key: bytes,
    now: datetime | None = None,
) -> IssuedQrToken:
    current = now or utcnow()
    org = await db.get(Organization, org_id)
    if org is None or org.status != "active":
        raise ProblemError(404, "org_not_found")
    raw_token = base64.urlsafe_b64encode(secrets.token_bytes(24)).decode("ascii").rstrip("=")
    row = PartnerQrToken(
        id=new_id(),
        org_id=org_id,
        created_by_user_id=created_by,
        token_hash=_qr_hash(secret_key, raw_token),
        pathway=pathway,
        expires_at=current + timedelta(minutes=ttl_minutes),
    )
    db.add(row)
    await db.flush()
    return IssuedQrToken(row=row, raw_token=raw_token)


async def redeem_qr_token(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    raw_token: str,
    secret_key: bytes,
    now: datetime | None = None,
) -> tuple[VerificationRecord, User]:
    current = now or utcnow()
    user = await db.get(User, user_id, with_for_update=True)
    if user is None:
        raise ProblemError(404, "user_not_found")
    if user.tier >= 2:
        raise ProblemError(409, "already_verified")

    token_row = await db.scalar(
        select(PartnerQrToken)
        .where(PartnerQrToken.token_hash == _qr_hash(secret_key, raw_token.strip()))
        .with_for_update()
    )
    if (
        token_row is None
        or token_row.revoked_at is not None
        or token_row.redeemed_at is not None
        or token_row.expires_at <= current
    ):
        raise ProblemError(400, "invalid_or_expired_qr_token")

    org = await db.get(Organization, token_row.org_id)
    if org is None or org.status != "active":
        raise ProblemError(400, "invalid_or_expired_qr_token")

    await consent_svc.grant(db, user_id, "id_verification")
    token_row.redeemed_by_user_id = user_id
    token_row.redeemed_at = current

    record = VerificationRecord(
        id=new_id(),
        user_id=user_id,
        route="partner_qr",
        status="approved",
        pathway=token_row.pathway,
        org_id=token_row.org_id,
        simulated=False,
        decided_at=current,
    )
    db.add(record)
    user = await _promote_to_tier_2(db, user_id)
    await db.flush()
    return record, user


# ---------------------------------------------------------------- route (b): vouching


@dataclass(frozen=True, slots=True)
class VouchRequestIssued:
    record: VerificationRecord
    vouch_code: str
    vouches_received: int


async def create_vouch_request(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    secret_key: bytes,
    now: datetime | None = None,
) -> VouchRequestIssued:
    current = now or utcnow()
    user = await db.get(User, user_id)
    if user is None:
        raise ProblemError(404, "user_not_found")
    if user.tier >= 2:
        raise ProblemError(409, "already_verified")

    await consent_svc.grant(db, user_id, "id_verification")

    # Supersede any prior pending vouch request so only one active code exists per user.
    await db.execute(
        update(VerificationRecord)
        .where(
            VerificationRecord.user_id == user_id,
            VerificationRecord.route == "vouch",
            VerificationRecord.status == "pending",
        )
        .values(status="expired", vouch_code_hash=None, decided_at=current)
    )

    code = "VCH-" + secrets.token_hex(6).upper()
    record = VerificationRecord(
        id=new_id(),
        user_id=user_id,
        route="vouch",
        status="pending",
        vouch_code_hash=_vouch_hash(secret_key, code),
        expires_at=current + timedelta(days=VOUCH_TTL_DAYS),
    )
    db.add(record)
    await db.flush()
    return VouchRequestIssued(record=record, vouch_code=code, vouches_received=0)


@dataclass(frozen=True, slots=True)
class VouchCastResult:
    record: VerificationRecord
    vouches_received: int
    promoted_to_tier2: bool


async def cast_vouch(
    db: AsyncSession,
    *,
    voucher_user_id: uuid.UUID,
    vouch_code: str,
    secret_key: bytes,
    now: datetime | None = None,
) -> VouchCastResult:
    current = now or utcnow()
    record = await db.scalar(
        select(VerificationRecord)
        .where(VerificationRecord.vouch_code_hash == _vouch_hash(secret_key, vouch_code))
        .with_for_update()
    )
    if (
        record is None
        or record.route != "vouch"
        or record.status != "pending"
        or record.expires_at is None
        or record.expires_at <= current
    ):
        raise ProblemError(400, "invalid_or_expired_vouch_code")
    if record.user_id == voucher_user_id:
        raise ProblemError(403, "self_vouch_forbidden")

    existing = await db.scalar(
        select(VerificationVouch.id).where(
            VerificationVouch.verification_id == record.id,
            VerificationVouch.voucher_user_id == voucher_user_id,
        )
    )
    if existing is not None:
        raise ProblemError(409, "already_vouched")

    db.add(
        VerificationVouch(
            id=new_id(),
            verification_id=record.id,
            subject_user_id=record.user_id,
            voucher_user_id=voucher_user_id,
        )
    )
    await db.flush()

    count = int(
        (
            await db.scalar(
                select(func.count())
                .select_from(VerificationVouch)
                .where(VerificationVouch.verification_id == record.id)
            )
        )
        or 0
    )
    promoted = False
    if count >= VOUCHES_REQUIRED:
        record.status = "approved"
        record.decided_at = current
        record.vouch_code_hash = None
        await _promote_to_tier_2(db, record.user_id)
        promoted = True
    await db.flush()
    return VouchCastResult(record=record, vouches_received=count, promoted_to_tier2=promoted)


# ---------------------------------------------------------------- route (c): ID + liveness


async def create_id_challenge(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    provider: VerificationProvider,
    now: datetime | None = None,
) -> VerificationRecord:
    current = now or utcnow()
    user = await db.get(User, user_id)
    if user is None:
        raise ProblemError(404, "user_not_found")
    if user.tier >= 2:
        raise ProblemError(409, "already_verified")

    await consent_svc.grant(db, user_id, "id_verification")
    action = secrets.choice(LIVENESS_ACTIONS)
    record = VerificationRecord(
        id=new_id(),
        user_id=user_id,
        route="id_liveness",
        status="pending",
        provider=provider.name,
        simulated=provider.is_simulated,
        liveness_challenge=action,
        expires_at=current + timedelta(minutes=CHALLENGE_TTL_MINUTES),
    )
    db.add(record)
    await db.flush()
    return record


async def submit_id_verification(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    verification_id: uuid.UUID,
    id_image_bytes: bytes,
    id_content_type: str | None,
    selfie_image_bytes: bytes,
    selfie_content_type: str | None,
    liveness_action_performed: str,
    capture_source: CaptureSource,
    fixture_id: str | None,
    provider: VerificationProvider,
    s3: S3Client,
    settings: Settings,
    secret_key: bytes,
    now: datetime | None = None,
) -> tuple[VerificationRecord, User]:
    current = now or utcnow()
    user = await db.get(User, user_id, with_for_update=True)
    if user is None:
        raise ProblemError(404, "user_not_found")
    if user.tier >= 2:
        raise ProblemError(409, "already_verified")

    record = await db.get(VerificationRecord, verification_id, with_for_update=True)
    if record is None or record.user_id != user_id or record.route != "id_liveness":
        raise ProblemError(404, "verification_not_found")
    if record.status != "pending":
        raise ProblemError(409, "verification_already_submitted")
    if record.expires_at is None or record.expires_at <= current:
        record.status = "expired"
        record.reason_code = "verification_expired"
        record.retry_guidance_key = "retry.verification_expired"
        record.decided_at = current
        await db.flush()
        raise ProblemError(410, "verification_challenge_expired")

    # Validate & strip EXIF in memory before anything else.
    id_clean = validate_and_strip_image(
        id_image_bytes,
        content_type=id_content_type,
        max_bytes=settings.verification_id_max_bytes,
    )
    selfie_clean = validate_and_strip_image(
        selfie_image_bytes,
        content_type=selfie_content_type,
        max_bytes=settings.verification_id_max_bytes,
    )

    if (
        hashlib.sha256(id_clean.png_bytes).digest()
        == hashlib.sha256(selfie_clean.png_bytes).digest()
    ):
        record.status = "rejected"
        record.liveness_passed = False
        record.reason_code = "prerecorded_selfie_rejected"
        record.retry_guidance_key = "retry.prerecorded_selfie_rejected"
        record.decided_at = current
        record.images_deleted_at = current
        await db.flush()
        return record, user

    eval_res = await provider.evaluate(
        id_image=id_clean.png_bytes,
        selfie_image=selfie_clean.png_bytes,
        liveness_challenge=record.liveness_challenge or "",
        liveness_action_performed=liveness_action_performed,
        capture_source=capture_source,
        fixture_id=fixture_id,
    )
    record.provider = eval_res.provider_name
    record.simulated = eval_res.simulated

    # FR-REG-11 & CLAUDE rule 10: Photos of minors are NEVER processed or stored.
    if _is_minor(eval_res.ocr.date_of_birth, current.date()):
        record.status = "rejected"
        record.reason_code = "minor_use_partner_path"
        record.retry_guidance_key = "retry.minor_use_partner_path"
        record.ocr_fields = None
        record.sex_field = None
        record.match_score = None
        record.liveness_passed = None
        record.decided_at = current
        record.images_deleted_at = current
        await db.flush()
        return record, user

    # FR-REG-6: Check OCR sex field is female. Gender is NEVER inferred from a face.
    ocr_sex = eval_res.ocr.sex.strip().upper()
    record.sex_field = eval_res.ocr.sex.strip()[:16]
    if ocr_sex not in ("F", "FEMALE"):
        record.status = "rejected"
        record.liveness_passed = eval_res.liveness.passed
        record.match_score = eval_res.match_score
        record.reason_code = "sex_field_not_female"
        record.retry_guidance_key = "retry.sex_field_not_female"
        record.ocr_fields = None
        record.decided_at = current
        record.images_deleted_at = current
        await db.flush()
        return record, user

    record.liveness_passed = eval_res.liveness.passed
    if not eval_res.liveness.passed or not eval_res.liveness.is_live:
        rc = eval_res.liveness.reason_code or "liveness_failed"
        record.status = "rejected"
        record.match_score = eval_res.match_score
        record.reason_code = rc
        record.retry_guidance_key = retry_key_for(rc)
        record.ocr_fields = None
        record.decided_at = current
        record.images_deleted_at = current
        await db.flush()
        return record, user

    record.match_score = eval_res.match_score
    if eval_res.match_score >= settings.verification_auto_approve_score:
        # Clear match: auto-approved; images deleted immediately at decision (nothing persisted).
        record.status = "approved"
        record.ocr_fields = None
        record.decided_at = current
        record.images_deleted_at = current
        user = await _promote_to_tier_2(db, user_id)
        await db.flush()
        return record, user

    if eval_res.match_score < settings.verification_review_min_score:
        # Low match: auto-rejected with retry guidance; images deleted at decision.
        record.status = "rejected"
        record.reason_code = "low_match_score"
        record.retry_guidance_key = "retry.low_match_score"
        record.ocr_fields = None
        record.decided_at = current
        record.images_deleted_at = current
        await db.flush()
        return record, user

    # Uncertain match: store encrypted images ONLY in the isolated ID bucket with capped TTL.
    box = id_bucket_box(settings, fallback_secret=secret_key)
    id_key, selfie_key = await store_verification_images(
        s3,
        id_bucket=settings.s3_id_bucket,
        box=box,
        user_id=user_id,
        record_id=record.id,
        id_png=id_clean.png_bytes,
        selfie_png=selfie_clean.png_bytes,
    )
    ttl_h = effective_ttl_hours(settings.id_image_ttl_hours)
    record.status = "in_review"
    record.id_image_key = id_key
    record.selfie_image_key = selfie_key
    record.images_expires_at = current + timedelta(hours=ttl_h)
    record.ocr_fields = {
        "full_name": eval_res.ocr.full_name,
        "date_of_birth": eval_res.ocr.date_of_birth.isoformat(),
        "sex": eval_res.ocr.sex,
    }
    await db.flush()
    return record, user


# ---------------------------------------------------------------- status & admin queue


async def user_status(
    db: AsyncSession, user_id: uuid.UUID
) -> tuple[User, Sequence[VerificationRecord], int | None]:
    user = await db.get(User, user_id)
    if user is None:
        raise ProblemError(404, "user_not_found")
    records = list(
        (
            await db.scalars(
                select(VerificationRecord)
                .where(VerificationRecord.user_id == user_id)
                .order_by(VerificationRecord.created_at.desc())
                .limit(20)
            )
        ).all()
    )
    pending_vouches: int | None = None
    for r in records:
        if r.route == "vouch" and r.status == "pending":
            pending_vouches = int(
                (
                    await db.scalar(
                        select(func.count())
                        .select_from(VerificationVouch)
                        .where(VerificationVouch.verification_id == r.id)
                    )
                )
                or 0
            )
            break
    return user, records, pending_vouches


async def list_review_queue(
    db: AsyncSession, *, limit: int = 50, now: datetime | None = None
) -> Sequence[VerificationRecord]:
    current = now or utcnow()
    rows = await db.scalars(
        select(VerificationRecord)
        .where(
            VerificationRecord.status == "in_review",
            VerificationRecord.images_expires_at > current,
        )
        .order_by(VerificationRecord.created_at.asc())
        .limit(limit)
    )
    return list(rows)


async def get_review_record(db: AsyncSession, verification_id: uuid.UUID) -> VerificationRecord:
    record = await db.get(VerificationRecord, verification_id)
    if record is None:
        raise ProblemError(404, "verification_not_found")
    return record


async def load_signed_review_image(
    db: AsyncSession,
    *,
    verification_id: uuid.UUID,
    kind: ImageKind,
    viewer_id: uuid.UUID,
    exp_ts: int,
    sig: str,
    s3: S3Client,
    settings: Settings,
    secret_key: bytes,
    now: datetime | None = None,
) -> tuple[bytes, VerificationRecord]:
    current = now or utcnow()
    if not verify_image_signature(
        verification_id=verification_id,
        kind=kind,
        viewer_id=viewer_id,
        exp_ts=exp_ts,
        sig=sig,
        secret_key=secret_key,
        now=current,
    ):
        raise ProblemError(403, "invalid_or_expired_signature")

    record = await db.get(VerificationRecord, verification_id)
    if record is None:
        raise ProblemError(404, "verification_not_found")
    if record.status != "in_review" or (
        record.images_expires_at is not None and record.images_expires_at <= current
    ):
        raise ProblemError(
            410, "images_not_available", detail="Images are visible only during review."
        )

    key = record.id_image_key if kind == "id" else record.selfie_image_key
    if not key:
        raise ProblemError(410, "images_not_available")

    box = id_bucket_box(settings, fallback_secret=secret_key)
    png_bytes = await load_verification_image(s3, id_bucket=settings.s3_id_bucket, box=box, key=key)
    return png_bytes, record


async def decide_verification(
    db: AsyncSession,
    *,
    verification_id: uuid.UUID,
    reviewer_id: uuid.UUID,
    decision: str,
    reason_code: str | None,
    s3: S3Client,
    id_bucket: str,
    now: datetime | None = None,
) -> tuple[VerificationRecord, User]:
    current = now or utcnow()
    record = await db.get(VerificationRecord, verification_id, with_for_update=True)
    if record is None:
        raise ProblemError(404, "verification_not_found")
    if record.status != "in_review":
        raise ProblemError(409, "verification_not_in_review")

    if decision == "reject" and not reason_code:
        raise ProblemError(422, "reason_required", detail="A rejection reason code is required.")

    await _delete_record_images(record, s3=s3, id_bucket=id_bucket, now=current)
    record.reviewer_id = reviewer_id
    record.decided_at = current

    if decision == "approve":
        record.status = "approved"
        record.reason_code = None
        record.retry_guidance_key = None
        user = await _promote_to_tier_2(db, record.user_id)
    else:
        record.status = "rejected"
        record.reason_code = reason_code
        record.retry_guidance_key = retry_key_for(reason_code)
        found_user = await db.get(User, record.user_id)
        if found_user is None:
            raise ProblemError(404, "user_not_found")
        user = found_user

    await db.flush()
    return record, user


async def revoke_user_verification(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    reviewer_id: uuid.UUID,
    reason_code: str,
    suspend_account: bool,
    s3: S3Client,
    id_bucket: str,
    now: datetime | None = None,
) -> User:
    current = now or utcnow()
    user = await db.get(User, user_id, with_for_update=True)
    if user is None:
        raise ProblemError(404, "user_not_found")

    user.tier = 1
    if suspend_account:
        user.status = "suspended"
        await db.execute(
            update(Session)
            .where(Session.user_id == user_id, Session.revoked_at.is_(None))
            .values(revoked_at=current)
        )

    records = list(
        (
            await db.scalars(
                select(VerificationRecord)
                .where(
                    VerificationRecord.user_id == user_id,
                    VerificationRecord.status.in_(("pending", "in_review", "approved")),
                )
                .with_for_update()
            )
        ).all()
    )
    for rec in records:
        if rec.id_image_key or rec.selfie_image_key:
            await _delete_record_images(rec, s3=s3, id_bucket=id_bucket, now=current)
        rec.status = "revoked"
        rec.reason_code = reason_code
        rec.retry_guidance_key = "retry.revoked"
        rec.vouch_code_hash = None
        rec.reviewer_id = reviewer_id
        rec.decided_at = current

    await db.flush()
    return user


# ---------------------------------------------------------------- TTL purge (FR-REG-7)


async def purge_expired_id_images(
    db: AsyncSession,
    *,
    s3: S3Client,
    id_bucket: str,
    ttl_hours: int,
    now: datetime | None = None,
) -> int:
    """Delete ID/selfie images past their TTL (default 24h, hard max 7 days) and expire rows."""
    current = now or utcnow()
    ttl = effective_ttl_hours(ttl_hours)
    cutoff = current - timedelta(hours=ttl)

    rows = list(
        (
            await db.scalars(
                select(VerificationRecord)
                .where(
                    (
                        VerificationRecord.images_expires_at.is_not(None)
                        & (VerificationRecord.images_expires_at <= current)
                    )
                    | (
                        (
                            VerificationRecord.id_image_key.is_not(None)
                            | VerificationRecord.selfie_image_key.is_not(None)
                        )
                        & (VerificationRecord.created_at <= cutoff)
                    )
                )
                .with_for_update()
            )
        ).all()
    )
    deleted_objects = 0
    for rec in rows:
        deleted_objects += await _delete_record_images(rec, s3=s3, id_bucket=id_bucket, now=current)
        if rec.status in ("pending", "in_review"):
            rec.status = "expired"
            rec.reason_code = "verification_expired"
            rec.retry_guidance_key = "retry.verification_expired"
            rec.decided_at = current

    # Expire stale pending challenges / vouch requests whose expires_at passed.
    await db.execute(
        update(VerificationRecord)
        .where(
            VerificationRecord.status == "pending",
            VerificationRecord.expires_at.is_not(None),
            VerificationRecord.expires_at <= current,
        )
        .values(
            status="expired",
            reason_code="verification_expired",
            retry_guidance_key="retry.verification_expired",
            vouch_code_hash=None,
            decided_at=current,
        )
    )

    orphan_deleted = await purge_expired_bucket_objects(s3, id_bucket=id_bucket, cutoff=cutoff)
    await db.flush()
    return deleted_objects + orphan_deleted

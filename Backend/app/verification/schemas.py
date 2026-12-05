"""Pydantic request and response schemas for Tier 2 verification."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

VerificationRoute = Literal["partner_qr", "vouch", "id_liveness"]
VerificationStatus = Literal["pending", "in_review", "approved", "rejected", "expired", "revoked"]
QrPathway = Literal["standard", "guardian_minor"]
AdminDecision = Literal["approve", "reject"]
RejectionReasonCode = Literal[
    "unclear_photo",
    "low_match_score",
    "liveness_failed",
    "prerecorded_selfie_rejected",
    "sex_field_not_female",
    "minor_use_partner_path",
    "admin_rejected",
]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---------------------------------------------------------------- disclosures & status


class ConsentInfoOut(BaseModel):
    what_collected: str
    why: str
    retention: str
    retention_hours: int
    max_retention_hours: int
    routes: list[VerificationRoute]
    simulated: bool
    provider_name: str
    provider_notice: str
    gender_policy: str
    minor_guidance: str


class VerificationRecordSummary(BaseModel):
    id: uuid.UUID
    route: VerificationRoute
    status: VerificationStatus
    pathway: QrPathway | None = None
    simulated: bool
    match_score: float | None = None
    reason_code: str | None = None
    retry_guidance: str | None = None
    created_at: datetime
    decided_at: datetime | None = None
    images_expires_at: datetime | None = None
    images_deleted_at: datetime | None = None


class VerificationStatusOut(BaseModel):
    tier: int
    records: list[VerificationRecordSummary]
    pending_vouches_received: int | None = None
    pending_vouches_required: int | None = None


# ---------------------------------------------------------------- route (a): partner QR


class QrTokenCreateIn(_In):
    pathway: QrPathway = "standard"
    ttl_minutes: int = Field(default=60, ge=5, le=1440)


class QrTokenOut(BaseModel):
    id: uuid.UUID
    org_id: uuid.UUID
    token: str = Field(description="One-time QR token; shown once.")
    qr_uri: str
    pathway: QrPathway
    expires_at: datetime


class QrRedeemIn(_In):
    token: str = Field(min_length=16, max_length=128)
    consent: Literal[True] = Field(description="Explicit consent required (FR-REG-8).")


class QrRedeemOut(BaseModel):
    verification_id: uuid.UUID
    tier: int
    status: VerificationStatus
    pathway: QrPathway
    decided_at: datetime
    message: str


# ---------------------------------------------------------------- route (b): vouching


class VouchRequestIn(_In):
    consent: Literal[True] = Field(description="Explicit consent required (FR-REG-8).")


class VouchRequestOut(BaseModel):
    verification_id: uuid.UUID
    vouch_code: str = Field(description="Share this code with two verified (Tier 2) members.")
    expires_at: datetime
    vouches_received: int
    vouches_required: int
    message: str


class VouchCastIn(_In):
    vouch_code: str = Field(min_length=8, max_length=128)


class VouchCastOut(BaseModel):
    verification_id: uuid.UUID
    status: VerificationStatus
    vouches_received: int
    vouches_required: int
    promoted_to_tier2: bool


# ---------------------------------------------------------------- route (c): ID + liveness


class IdChallengeIn(_In):
    consent: Literal[True] = Field(description="Explicit consent required (FR-REG-8).")


class IdChallengeOut(BaseModel):
    verification_id: uuid.UUID
    liveness_action: str
    instructions: str
    expires_at: datetime
    simulated: bool
    provider_name: str
    provider_notice: str
    gender_policy: str
    available_synthetic_fixtures: list[str] = Field(
        default_factory=list,
        description="Populated ONLY when SimulatedProvider is active.",
    )


class IdSubmitOut(BaseModel):
    verification_id: uuid.UUID
    tier: int
    status: VerificationStatus
    simulated: bool
    provider_name: str
    match_score: float | None = None
    reason_code: str | None = None
    retry_guidance: str | None = None
    images_stored: bool
    images_deleted_at: datetime | None = None
    images_expires_at: datetime | None = None
    message: str


# ---------------------------------------------------------------- admin queue & revocation


class OcrFieldsOut(BaseModel):
    full_name: str
    date_of_birth: str
    sex: str


class AdminQueueItemOut(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    status: VerificationStatus
    provider: str | None
    simulated: bool
    sex_field: str | None
    ocr_fields: OcrFieldsOut | None
    match_score: float | None
    liveness_passed: bool | None
    created_at: datetime
    images_expires_at: datetime | None
    id_image_url: str | None = None
    selfie_image_url: str | None = None
    urls_expire_at: datetime | None = None


class AdminDecisionIn(_In):
    decision: AdminDecision
    reason_code: RejectionReasonCode | None = None


class AdminDecisionOut(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    status: VerificationStatus
    reason_code: str | None = None
    retry_guidance: str | None = None
    reviewer_id: uuid.UUID
    decided_at: datetime
    images_deleted_at: datetime | None = None
    user_tier: int


class RevokeUserIn(_In):
    reason_code: str = Field(min_length=2, max_length=64, pattern=r"^[a-z][a-z0-9_]{1,63}$")
    suspend_account: bool = False


class RevokeUserOut(BaseModel):
    user_id: uuid.UUID
    tier: int
    account_status: str
    reason_code: str
    revoked_at: datetime

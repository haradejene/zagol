"""Request and response models for sharing, the admin portal and super admin.

Admin-facing models are allow-lists: they carry the shared-case id, case code and what she chose
to share, never her account id, vault case id, `owner_ref` or her wrapped thread key. A test walks
every admin response for identity values.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ShareMode = Literal["anonymous", "identified"]
CaseStatus = Literal["draft", "received", "in_progress", "referred", "resolved", "withdrawn"]
SevName = Literal["none", "low", "medium", "high", "critical"]
BandName = Literal["low", "elevated", "high", "critical"]
PlanName = Literal["free", "pro", "insights", "enterprise"]
LangCode = Literal["en", "am", "om", "ti"]
B64 = Field(min_length=4, max_length=512, pattern=r"^[A-Za-z0-9_\-]+={0,2}$")


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---------------------------------------------------------------- her side


class OrgSummary(BaseModel):
    id: uuid.UUID
    name: str


class RecipientOut(BaseModel):
    member_id: uuid.UUID
    public_key: str = Field(description="X25519 public key, base64url. Wrap item keys to it.")


class PreviewOut(BaseModel):
    org: OrgSummary
    mode: ShareMode
    recipients: list[RecipientOut]
    lines: list[str] = Field(description="What the organisation will see (FR-SUB-2, G11).")
    ai_enabled: bool


class ShareItemIn(_In):
    ref: int = Field(ge=0, le=999, description="Client index; the response maps it to an id.")
    kind: Literal["evidence", "note", "identity"] = "evidence"
    size_bytes: int = Field(ge=1)
    mime: str = Field(min_length=1, max_length=128, pattern=r"^[\w.+\-]+/[\w.+\-]+$")
    captured_at: datetime | None = None
    category: str | None = Field(default=None, max_length=32, pattern=r"^[a-z_]+$")
    severity: SevName | None = None
    reason_codes: list[str] = Field(default_factory=list, max_length=20)
    item_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    wrapped_keys: dict[uuid.UUID, str] = Field(
        min_length=1, max_length=50, description="member_id -> item key sealed to that member."
    )


class ShareIn(_In):
    org_id: uuid.UUID
    case_id: uuid.UUID
    mode: ShareMode
    allow_referral: bool = False
    consent: Literal[True] = Field(description="Must be true: she confirmed the preview.")
    thread_public_key: str = Field(description="Per-share X25519 public key (32 bytes, b64url).")
    thread_key_wrapped: str = Field(
        min_length=4, max_length=512, description="Thread private key sealed to HER public key."
    )
    items: list[ShareItemIn] = Field(min_length=1, max_length=50)


class DraftItemOut(BaseModel):
    ref: int
    id: uuid.UUID
    upload_path: str


class DraftOut(BaseModel):
    id: uuid.UUID
    case_code: str
    status: CaseStatus
    items: list[DraftItemOut]


class ReferralSeen(BaseModel):
    referral_id: str
    name: str
    kind: str
    referred_at: datetime


class ShareOut(BaseModel):
    id: uuid.UUID
    case_id: uuid.UUID
    org: OrgSummary
    mode: ShareMode
    case_code: str
    status: CaseStatus
    allow_referral: bool
    shared_at: datetime
    status_changed_at: datetime | None
    withdrawn_at: datetime | None
    referrals: list[ReferralSeen] = Field(default_factory=list)
    thread_public_key: str | None = None
    thread_key_wrapped: str | None = None


class MessageIn(_In):
    body_ct: str = Field(min_length=4, max_length=90_000)
    wrapped_keys: dict[str, str] = Field(
        min_length=2, max_length=51, description='"survivor" and member ids -> sealed key.'
    )


class MessageOut(BaseModel):
    id: uuid.UUID
    sender: Literal["survivor", "advocate"]
    body_ct: str
    wrapped_key: str | None = Field(description="The message key sealed for the reader.")
    sent_at: datetime


class ThreadOut(BaseModel):
    case_code: str
    thread_public_key: str
    recipients: list[RecipientOut]
    messages: list[MessageOut]


class Posted(BaseModel):
    id: uuid.UUID
    sent_at: datetime


# ---------------------------------------------------------------- admin


class MfaEnrollOut(BaseModel):
    secret: str = Field(description="Base32 TOTP secret; shown once.")
    otpauth_uri: str


class MfaVerifyIn(_In):
    code: str = Field(pattern=r"^\d{6}$")


class MfaVerifyOut(BaseModel):
    verified: bool
    valid_for_s: int


class MemberOut(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    role: Literal["advocate", "manager"]
    has_public_key: bool
    created_at: datetime


class MemberIn(_In):
    user_id: uuid.UUID
    role: Literal["advocate", "manager"] = "advocate"


class PublicKeyIn(_In):
    public_key: str


class InboxEntry(BaseModel):
    id: uuid.UUID
    case_code: str
    mode: ShareMode
    status: CaseStatus
    severity: SevName | None
    risk_band: BandName | None
    action_ids: list[str]
    items: int
    shared_at: datetime
    status_changed_at: datetime | None


class AdminItemOut(BaseModel):
    id: uuid.UUID
    kind: str
    mime: str
    size_bytes: int
    captured_at: datetime | None
    category: str | None
    severity: str | None
    reason_codes: list[str]
    item_hash: str | None
    wrapped_key: str | None = Field(
        description="Item key sealed to YOUR key; null if shared before you joined."
    )


class AdminReferralOut(BaseModel):
    referral_id: str
    name: str
    referred_at: datetime


class AdminCaseOut(BaseModel):
    id: uuid.UUID
    case_code: str
    mode: ShareMode
    status: CaseStatus
    allow_referral: bool
    severity: SevName | None
    risk_band: BandName | None
    action_ids: list[str]
    triaged_at: datetime | None
    shared_at: datetime
    status_changed_at: datetime | None
    thread_public_key: str
    my_member_id: uuid.UUID
    recipients: list[RecipientOut]
    items: list[AdminItemOut]
    referrals: list[AdminReferralOut]


class StatusIn(_In):
    status: Literal["received", "in_progress", "resolved"]


class TriageSaveIn(_In):
    severity: SevName
    risk_band: BandName
    action_ids: list[str] = Field(default_factory=list, max_length=9)


class NoteIn(_In):
    body_ct: str = Field(min_length=4, max_length=90_000)
    wrapped_keys: dict[str, str] = Field(min_length=1, max_length=50)


class NoteOut(BaseModel):
    id: uuid.UUID
    author_member_id: uuid.UUID | None
    body_ct: str
    wrapped_key: str | None
    created_at: datetime


class ReferralServiceOut(BaseModel):
    id: str
    name: str
    kind: str
    region: str
    contact: str
    languages: list[str]
    verified: bool
    note: str | None


class ReferIn(_In):
    referral_id: str = Field(max_length=64)


class AuditOut(BaseModel):
    id: uuid.UUID
    at: datetime
    actor_kind: str
    actor_id: uuid.UUID | None
    action: str
    target_kind: str | None
    target_id: uuid.UUID | None
    meta: dict[str, object]


class SubscriptionOut(BaseModel):
    org_id: uuid.UUID
    plan: PlanName
    status: str
    period_end: datetime | None
    active: bool
    features: list[str]


# ---------------------------------------------------------------- admin AI


class AiText(_In):
    ref: uuid.UUID = Field(description="Shared item id the text was decrypted from.")
    text: str = Field(min_length=1, max_length=8000)


class AiCaseIn(_In):
    case_id: uuid.UUID
    texts: list[AiText] = Field(min_length=1, max_length=20)
    names_to_hide: list[str] = Field(default_factory=list, max_length=20)


class AiSummaryIn(AiCaseIn):
    lang: LangCode = "en"


class AiReportIn(AiCaseIn):
    lang: Literal["en", "am"] = "en"
    audience: Literal["police", "legal_aid"] = "legal_aid"


class AiTranslateIn(_In):
    case_id: uuid.UUID
    text: str = Field(min_length=1, max_length=8000)
    source_lang: LangCode | None = None
    target_lang: LangCode
    names_to_hide: list[str] = Field(default_factory=list, max_length=20)


class _AiOut(BaseModel):
    suggestion: Literal[True] = True
    label: str
    redacted: bool = Field(description="True when identity was hidden from the AI (anonymous).")
    degraded: bool = False
    prompt_version: str


class ActionOut(BaseModel):
    id: str
    title: str


class ReferralOption(BaseModel):
    id: str
    name: str
    kind: str
    verified: bool


class TriageOut(_AiOut):
    severity: SevName
    risk_band: BandName
    reason: str | None
    key_item_refs: list[str]
    actions: list[ActionOut]
    referral_options: list[ReferralOption]
    needs_urgent_attention: bool


class SummaryOut(_AiOut):
    problem: str
    key_evidence: list[str]
    situation: str


class ActionsOut(_AiOut):
    actions: list[ActionOut]
    referral_options: list[ReferralOption]


class TimelineOut(BaseModel):
    when: str
    what: str


class EvidenceOut(BaseModel):
    ref: str
    sha256: str | None
    note: str | None


class ReportOut(_AiOut):
    draft: Literal[True] = True
    lang: Literal["en", "am"]
    facts: list[str]
    timeline: list[TimelineOut]
    evidence: list[EvidenceOut]
    requested_action: str
    confirm_count: int
    needs_native_review: bool


class TranslateOut(_AiOut):
    translation: str
    uncertain_terms: list[str]
    needs_native_review: bool


# ---------------------------------------------------------------- super admin


class OrgCreateIn(_In):
    name: str = Field(min_length=2, max_length=120)
    manager_user_id: uuid.UUID


class OrgStatusIn(_In):
    status: Literal["active", "suspended"]


class OrgOut(BaseModel):
    id: uuid.UUID
    name: str
    status: str
    created_at: datetime
    subscription: SubscriptionOut | None


class ActivateIn(_In):
    plan: PlanName
    months: int = Field(default=1, ge=1, le=36)


class ExtendIn(_In):
    months: int = Field(ge=1, le=36)


class PlanOut(BaseModel):
    id: PlanName
    features: list[str]
    description: str

"""SQLAlchemy ORM models, one module per table group (ARCHITECTURE section 4).

Importing this package registers every model on `Base.metadata` (Alembic relies on it).
Tables arrive per slice (plan 000 decision 14); S3 adds the core tables.
"""

from app.db.models.advocate import (
    AdminMfa,
    CaseMessage,
    CaseNote,
    Organization,
    OrgMember,
    Referral,
    SharedCase,
    SharedItem,
    SharedPayload,
    Subscription,
    SuperAdmin,
)
from app.db.models.audit import AuditLog
from app.db.models.auth import AuthIdentity, Consent, KeyBag, Session
from app.db.models.circle import Alert, TakeoverItem, TrustedContact
from app.db.models.community import (
    CommunityMemberAction,
    CommunityMembership,
    CommunityMessage,
    CommunityReport,
)
from app.db.models.insights import InsightEvent
from app.db.models.kb import KbChunk, KbDocument
from app.db.models.model_registry import ModelRegistry
from app.db.models.packs import Pack
from app.db.models.photo import GroupBlocklist, ProtectedHash, TakedownLog
from app.db.models.telegram import TelegramGroupConfig, TelegramLink
from app.db.models.users import User
from app.db.models.vault import Case, ChainReceipt, EvidenceItem
from app.db.models.verification import PartnerQrToken, VerificationRecord, VerificationVouch

__all__ = [
    "AdminMfa",
    "Alert",
    "AuditLog",
    "AuthIdentity",
    "Case",
    "CaseMessage",
    "CaseNote",
    "ChainReceipt",
    "CommunityMemberAction",
    "CommunityMembership",
    "CommunityMessage",
    "CommunityReport",
    "Consent",
    "EvidenceItem",
    "GroupBlocklist",
    "InsightEvent",
    "KbChunk",
    "KbDocument",
    "KeyBag",
    "ModelRegistry",
    "OrgMember",
    "Organization",
    "Pack",
    "PartnerQrToken",
    "ProtectedHash",
    "Referral",
    "Session",
    "SharedCase",
    "SharedItem",
    "SharedPayload",
    "Subscription",
    "SuperAdmin",
    "TakedownLog",
    "TakeoverItem",
    "TelegramGroupConfig",
    "TelegramLink",
    "TrustedContact",
    "User",
    "VerificationRecord",
    "VerificationVouch",
]

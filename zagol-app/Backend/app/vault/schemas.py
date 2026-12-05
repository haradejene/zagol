"""Pydantic request/response schemas for the zero-knowledge vault (`/api/v1/cases`, `/items`)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.ai.reasons import ReasonCode
from app.auth.keybag import B64
from app.core.time import ensure_utc
from app.vault.crypto import ITEM_KEY_BYTES, SEALED_BOX_OVERHEAD

CaseStatus = Literal["open", "archived", "shared"]
CasePatchStatus = Literal["open", "archived"]
ShareMode = Literal["none", "anonymous", "identified"]
ItemSource = Literal["app", "telegram", "share"]
ItemCategory = Literal[
    "sextortion",
    "threat",
    "harassment",
    "doxxing_threat",
    "stalking",
    "impersonation",
    "other",
]
ItemSeverity = Literal["none", "low", "medium", "high", "critical"]

MAX_ENCRYPTED_META = 2048
MIN_WRAPPED_ITEM_KEY = SEALED_BOX_OVERHEAD + 16
MAX_WRAPPED_ITEM_KEY = 512


class CaseCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title_ct: B64 = Field(description="Client-encrypted case title (base64url).")
    insight_opt_in: bool = False

    def model_post_init(self, _ctx: Any) -> None:
        if not 1 <= len(self.title_ct) <= MAX_ENCRYPTED_META:
            raise ValueError("title_ct size out of range")


class CasePatchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title_ct: B64 | None = None
    status: CasePatchStatus | None = None
    insight_opt_in: bool | None = None

    def model_post_init(self, _ctx: Any) -> None:
        if self.title_ct is not None and not 1 <= len(self.title_ct) <= MAX_ENCRYPTED_META:
            raise ValueError("title_ct size out of range")


MAX_NOTES_CT = 64 * 1024


class CaseNotesIn(BaseModel):
    """Her private notes for a case (FR-EVD-9), encrypted in her browser. `null` clears them."""

    model_config = ConfigDict(extra="forbid")

    notes_ct: B64 | None = Field(
        default=None, description="Client-encrypted notes (base64url), or null to clear."
    )

    def model_post_init(self, _ctx: Any) -> None:
        if self.notes_ct is not None and not 1 <= len(self.notes_ct) <= MAX_NOTES_CT:
            raise ValueError("notes_ct size out of range")


class CaseNotesOut(BaseModel):
    notes_ct: B64 | None = Field(description="Client-encrypted notes, or null when none.")
    updated_at: datetime | None


class CaseOut(BaseModel):
    id: uuid.UUID
    title_ct: B64
    status: str
    share_mode: str
    insight_opt_in: bool
    genesis_hash: str
    last_chain_hash: str
    next_seq: int
    item_count: int
    created_at: datetime
    updated_at: datetime


class ItemMetadataIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item_id: uuid.UUID
    source: ItemSource = "app"
    wrapped_item_key: B64
    sender_ct: B64 | None = None
    sender_tag: B64 | None = None
    captured_at: datetime
    category: ItemCategory
    severity: ItemSeverity
    reason_codes: list[ReasonCode] = Field(default_factory=list, max_length=32)
    item_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    mime: str = Field(min_length=3, max_length=128, pattern=r"^[a-z0-9.+_-]+/[a-z0-9.+_-]+$")
    expected_seq: int | None = Field(default=None, ge=0)

    @field_validator("captured_at")
    @classmethod
    def _require_aware_utc(cls, v: datetime) -> datetime:
        return ensure_utc(v)

    def model_post_init(self, _ctx: Any) -> None:
        expected_sealed = SEALED_BOX_OVERHEAD + ITEM_KEY_BYTES
        if not expected_sealed <= len(self.wrapped_item_key) <= MAX_WRAPPED_ITEM_KEY:
            raise ValueError("wrapped_item_key size out of range")
        if self.sender_ct is not None and len(self.sender_ct) > MAX_ENCRYPTED_META:
            raise ValueError("sender_ct size out of range")
        if self.sender_tag is not None and len(self.sender_tag) != 32:
            raise ValueError("sender_tag must be 32 bytes")


class ReceiptOut(BaseModel):
    id: uuid.UUID
    case_id: uuid.UUID
    seq: int
    chain_hash: str
    received_at: datetime
    signature: B64
    key_id: str


class ItemOut(BaseModel):
    id: uuid.UUID
    case_id: uuid.UUID
    seq: int
    source: str
    wrapped_item_key: B64
    sender_ct: B64 | None
    sender_tag: B64 | None
    captured_at: datetime
    category: str
    severity: str
    reason_codes: list[str]
    item_hash: str
    prev_chain_hash: str
    chain_hash: str
    size_bytes: int
    mime: str
    created_at: datetime


class ItemCreateOut(BaseModel):
    item: ItemOut
    receipt: ReceiptOut


class ChainLinkOut(BaseModel):
    seq: int
    item_id: uuid.UUID
    item_hash: str
    prev_chain_hash: str
    chain_hash: str
    captured_at: datetime


class CaseChainOut(BaseModel):
    case_id: uuid.UUID
    genesis_hash: str
    server_verify_key: B64
    key_id: str
    chain_valid: bool
    broken_seq: int | None
    items: list[ChainLinkOut]
    receipts: list[ReceiptOut]

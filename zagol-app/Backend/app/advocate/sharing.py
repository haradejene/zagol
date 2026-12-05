"""Explicit, per-case sharing with an organisation (SRS 4.12 FR-SUB-1..6, ARCHITECTURE 5).

Flow (her client does all crypto; the server never sees plaintext or her private key):
1. `preview`: the org's recipients (members with a public key) and what will be shared.
2. `create_draft`: she picks anonymous or identified. For every item her client generates a fresh
   item key, wraps it to EACH recipient (`shared_payloads`), and states metadata she chooses to
   share. The server assigns opaque shared-item ids (never her vault ids).
3. `upload_blob`: her client re-encrypts each item with the fresh key (AAD binds the shared item
   id) and uploads the ciphertext under her storage prefix (deleted with her account).
4. `submit`: all blobs present -> `received`; now visible to the org's inbox.
`withdraw` deletes blobs, items, wrapped keys, messages, notes and referrals at once.

Anonymous mode: nothing that identifies her reaches the org. `user_id`/`case_id` stay server-side,
`owner_ref` is an org-scoped HMAC kept server-side, the thread uses a per-share key pair.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Literal

import anyio
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.advocate import orgs
from app.advocate.catalogue import action_catalogue, referral_directory
from app.advocate.codec import enc
from app.core.errors import ProblemError
from app.core.storage import delete_prefix, user_prefix
from app.core.time import utcnow
from app.db.models import (
    Case,
    CaseMessage,
    CaseNote,
    Organization,
    OrgMember,
    Referral,
    SharedCase,
    SharedItem,
    SharedPayload,
)
from app.vault.service import _get_object_sync, _put_object_sync

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client

ShareMode = Literal["anonymous", "identified"]
ItemKind = Literal["evidence", "note", "identity"]
ADMIN_HIDDEN = ("draft", "withdrawn")
ACTIVE = ("draft", "received", "in_progress", "referred")
ADMIN_STATUSES = ("received", "in_progress", "resolved")
MAX_ACTIVE_PER_ORG = 20
_CODE_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"  # Crockford base32


def new_case_code() -> str:
    raw = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(8))
    return f"ZG-{raw[:4]}-{raw[4:]}"


def owner_ref(pepper: bytes, org_id: uuid.UUID, user_id: uuid.UUID) -> bytes:
    """Org-scoped pseudonym: the same survivor maps to different refs in different orgs."""
    return hmac.new(pepper, b"share-owner:" + org_id.bytes + user_id.bytes, hashlib.sha256).digest()


def shared_prefix(user_id: uuid.UUID, shared_case_id: uuid.UUID) -> str:
    return f"{user_prefix(user_id)}shared/{shared_case_id}/"


# ---------------------------------------------------------------- her side


@dataclass(frozen=True, slots=True)
class ItemDraft:
    ref: int
    kind: ItemKind
    size_bytes: int
    mime: str
    wrapped_keys: dict[uuid.UUID, bytes]
    captured_at: datetime | None = None
    category: str | None = None
    severity: str | None = None
    reason_codes: tuple[str, ...] = ()
    item_hash: str | None = None


@dataclass(frozen=True, slots=True)
class Draft:
    shared: SharedCase
    item_ids: dict[int, uuid.UUID] = field(default_factory=dict)


async def preview(db: AsyncSession, org_id: uuid.UUID) -> tuple[Organization, Sequence[OrgMember]]:
    org = await orgs.active_org(db, org_id)
    return org, await orgs.recipients(db, org_id)


async def create_draft(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    org_id: uuid.UUID,
    case_id: uuid.UUID,
    mode: ShareMode,
    allow_referral: bool,
    thread_public_key: bytes,
    thread_key_wrapped: bytes,
    items: Sequence[ItemDraft],
    pepper: bytes,
) -> Draft:
    await orgs.active_org(db, org_id)
    case = await db.scalar(select(Case).where(Case.id == case_id, Case.user_id == user_id))
    if case is None:
        raise ProblemError(404, "case_not_found")
    dup = await db.scalar(
        select(SharedCase.id).where(
            SharedCase.case_id == case_id,
            SharedCase.org_id == org_id,
            SharedCase.status.in_(ACTIVE),
        )
    )
    if dup is not None:
        raise ProblemError(409, "already_shared", extra={"share_id": str(dup)})
    ref = owner_ref(pepper, org_id, user_id)
    active = await db.scalar(
        select(func.count())
        .select_from(SharedCase)
        .where(SharedCase.owner_ref == ref, SharedCase.status.in_(ACTIVE))
    )
    if (active or 0) >= MAX_ACTIVE_PER_ORG:
        raise ProblemError(429, "too_many_shares")

    members = await orgs.recipients(db, org_id)
    if not members:
        raise ProblemError(409, "no_recipients", detail="This organisation cannot receive yet.")
    expected = {m.id for m in members}
    for item in items:
        if set(item.wrapped_keys) != expected:
            raise ProblemError(
                409,
                "recipients_changed",
                detail="The organisation's recipients changed. Refresh the preview.",
                extra={"recipients": sorted(str(m) for m in expected)},
            )
        if item.kind == "identity" and mode != "identified":
            raise ProblemError(422, "identity_requires_identified")

    shared = SharedCase(
        user_id=user_id,
        case_id=case_id,
        org_id=org_id,
        share_mode=mode,
        case_code=new_case_code(),
        owner_ref=ref,
        status="draft",
        allow_referral=allow_referral,
        thread_public_key=thread_public_key,
        thread_key_wrapped=thread_key_wrapped,
    )
    db.add(shared)
    await db.flush()
    ids: dict[int, uuid.UUID] = {}
    for item in items:
        row = SharedItem(
            shared_case_id=shared.id,
            kind=item.kind,
            size_bytes=item.size_bytes,
            mime=item.mime,
            captured_at=item.captured_at,
            category=item.category,
            severity=item.severity,
            reason_codes=list(item.reason_codes),
            item_hash=item.item_hash,
        )
        db.add(row)
        await db.flush()
        ids[item.ref] = row.id
        for member_id, wrapped in item.wrapped_keys.items():
            db.add(
                SharedPayload(
                    shared_case_id=shared.id,
                    shared_item_id=row.id,
                    member_id=member_id,
                    wrapped_item_key=wrapped,
                )
            )
    await db.flush()
    return Draft(shared, ids)


async def own_share(
    db: AsyncSession, user_id: uuid.UUID, shared_case_id: uuid.UUID, *, for_update: bool = False
) -> SharedCase:
    q = select(SharedCase).where(SharedCase.id == shared_case_id, SharedCase.user_id == user_id)
    if for_update:
        q = q.with_for_update()
    shared = await db.scalar(q)
    if shared is None:
        raise ProblemError(404, "share_not_found")
    return shared


async def upload_blob(
    db: AsyncSession,
    s3: S3Client,
    bucket: str,
    *,
    user_id: uuid.UUID,
    shared_case_id: uuid.UUID,
    item_id: uuid.UUID,
    data: bytes,
) -> SharedItem:
    shared = await own_share(db, user_id, shared_case_id, for_update=True)
    if shared.status != "draft":
        raise ProblemError(409, "share_not_draft")
    item = await db.get(SharedItem, item_id)
    if item is None or item.shared_case_id != shared.id:
        raise ProblemError(404, "item_not_found")
    if len(data) != item.size_bytes:
        raise ProblemError(422, "size_mismatch")
    key = f"{shared_prefix(user_id, shared.id)}{item.id}.bin"
    await anyio.to_thread.run_sync(_put_object_sync, s3, bucket, key, data)
    item.ciphertext_ref = key
    await db.flush()
    return item


async def submit(db: AsyncSession, *, user_id: uuid.UUID, shared_case_id: uuid.UUID) -> SharedCase:
    shared = await own_share(db, user_id, shared_case_id, for_update=True)
    if shared.status != "draft":
        raise ProblemError(409, "share_not_draft")
    missing = await db.scalar(
        select(func.count())
        .select_from(SharedItem)
        .where(SharedItem.shared_case_id == shared.id, SharedItem.ciphertext_ref.is_(None))
    )
    if missing:
        raise ProblemError(409, "items_missing", extra={"missing": int(missing)})
    now = utcnow()
    shared.status, shared.shared_at, shared.status_changed_at = "received", now, now
    await db.flush()
    return shared


async def list_shares(
    db: AsyncSession, user_id: uuid.UUID
) -> Sequence[tuple[SharedCase, Organization]]:
    rows = await db.execute(
        select(SharedCase, Organization)
        .join(Organization, Organization.id == SharedCase.org_id)
        .where(SharedCase.user_id == user_id)
        .order_by(SharedCase.shared_at.desc())
    )
    return [(s, o) for s, o in rows]


async def referrals_of(db: AsyncSession, shared_case_id: uuid.UUID) -> Sequence[Referral]:
    rows = await db.scalars(
        select(Referral)
        .where(Referral.shared_case_id == shared_case_id)
        .order_by(Referral.referred_at)
    )
    return list(rows)


async def withdraw(
    db: AsyncSession, s3: S3Client, bucket: str, *, user_id: uuid.UUID, shared_case_id: uuid.UUID
) -> tuple[SharedCase, int]:
    """Remove everything the org could read; keep a content-free row so she sees the outcome."""
    shared = await own_share(db, user_id, shared_case_id, for_update=True)
    if shared.status == "withdrawn":
        return shared, 0
    removed = await delete_prefix(s3, bucket, shared_prefix(user_id, shared.id))
    for model in (SharedPayload, SharedItem, CaseMessage, CaseNote, Referral):
        await db.execute(delete(model).where(model.shared_case_id == shared.id))
    now = utcnow()
    shared.status, shared.withdrawn_at, shared.status_changed_at = "withdrawn", now, now
    shared.severity = shared.risk_band = shared.triaged_at = None
    shared.action_ids = []
    shared.allow_referral = False
    await db.flush()
    return shared, removed


# ---------------------------------------------------------------- organisation side


async def visible_case(
    db: AsyncSession, org_id: uuid.UUID, shared_case_id: uuid.UUID, *, for_update: bool = False
) -> SharedCase:
    """A case of THIS org that is submitted and not withdrawn; otherwise 404 (no existence leak)."""
    q = select(SharedCase).where(
        SharedCase.id == shared_case_id,
        SharedCase.org_id == org_id,
        SharedCase.status.not_in(ADMIN_HIDDEN),
    )
    if for_update:
        q = q.with_for_update()
    shared = await db.scalar(q)
    if shared is None:
        raise ProblemError(404, "case_not_found")
    return shared


@dataclass(frozen=True, slots=True)
class InboxFilters:
    status: str | None = None
    severity: str | None = None
    mode: str | None = None
    since: datetime | None = None
    until: datetime | None = None
    sort: Literal["newest", "severity"] = "newest"
    limit: int = 50


_SEV_RANK = {"critical": 4, "high": 3, "medium": 2, "low": 1, "none": 0}


async def inbox(
    db: AsyncSession, org_id: uuid.UUID, f: InboxFilters
) -> Sequence[tuple[SharedCase, int]]:
    counts = (
        select(SharedItem.shared_case_id, func.count().label("n"))
        .group_by(SharedItem.shared_case_id)
        .subquery()
    )
    q = (
        select(SharedCase, func.coalesce(counts.c.n, 0))
        .outerjoin(counts, counts.c.shared_case_id == SharedCase.id)
        .where(SharedCase.org_id == org_id, SharedCase.status.not_in(ADMIN_HIDDEN))
    )
    if f.status:
        q = q.where(SharedCase.status == f.status)
    if f.severity:
        q = q.where(SharedCase.severity == f.severity)
    if f.mode:
        q = q.where(SharedCase.share_mode == f.mode)
    if f.since:
        q = q.where(SharedCase.shared_at >= f.since)
    if f.until:
        q = q.where(SharedCase.shared_at < f.until)
    rows = [(s, int(n)) for s, n in await db.execute(q)]
    if f.sort == "severity":
        rows.sort(key=lambda r: (_SEV_RANK.get(r[0].severity or "", -1), r[0].shared_at),
                  reverse=True)  # fmt: skip
    else:
        rows.sort(key=lambda r: r[0].shared_at, reverse=True)
    return rows[: f.limit]


async def items_of(db: AsyncSession, shared_case_id: uuid.UUID) -> Sequence[SharedItem]:
    rows = await db.scalars(
        select(SharedItem)
        .where(SharedItem.shared_case_id == shared_case_id)
        .order_by(SharedItem.captured_at.nulls_last(), SharedItem.created_at)
    )
    return list(rows)


async def case_items(
    db: AsyncSession, shared_case_id: uuid.UUID, member_id: uuid.UUID
) -> Sequence[tuple[SharedItem, bytes | None]]:
    """Items with the key wrapped for this member (None: shared before they joined)."""
    rows = await db.execute(
        select(SharedItem, SharedPayload.wrapped_item_key)
        .outerjoin(
            SharedPayload,
            (SharedPayload.shared_item_id == SharedItem.id)
            & (SharedPayload.member_id == member_id),
        )
        .where(SharedItem.shared_case_id == shared_case_id)
        .order_by(SharedItem.captured_at.nulls_last(), SharedItem.created_at)
    )
    return [(i, k) for i, k in rows]


async def item_blob(
    db: AsyncSession,
    s3: S3Client,
    bucket: str,
    *,
    shared: SharedCase,
    item_id: uuid.UUID,
    member_id: uuid.UUID,
) -> bytes:
    found = await db.scalar(
        select(SharedItem)
        .join(SharedPayload, SharedPayload.shared_item_id == SharedItem.id)
        .where(
            SharedItem.id == item_id,
            SharedItem.shared_case_id == shared.id,
            SharedPayload.member_id == member_id,
        )
    )
    if found is None or found.ciphertext_ref is None:
        raise ProblemError(404, "item_not_found")
    return await anyio.to_thread.run_sync(_get_object_sync, s3, bucket, found.ciphertext_ref)


async def set_status(db: AsyncSession, shared: SharedCase, status: str) -> str:
    if status not in ADMIN_STATUSES:
        raise ProblemError(422, "invalid_status")
    previous = shared.status
    shared.status, shared.status_changed_at = status, utcnow()
    await db.flush()
    return previous


async def save_triage(
    db: AsyncSession,
    shared: SharedCase,
    *,
    severity: str,
    risk_band: str,
    action_ids: Sequence[str],
) -> None:
    """The advocate's decision after reviewing an AI suggestion (G6: no free text stored)."""
    catalogue = action_catalogue()
    unknown = [a for a in action_ids if a not in catalogue]
    if unknown:
        raise ProblemError(422, "unknown_action", extra={"count": len(unknown)})
    shared.severity, shared.risk_band = severity, risk_band
    shared.action_ids, shared.triaged_at = list(dict.fromkeys(action_ids)), utcnow()
    await db.flush()


async def refer(
    db: AsyncSession, shared: SharedCase, *, referral_id: str, member_id: uuid.UUID
) -> Referral:
    """Record a referral decision (no automatic sending: the advocate contacts the service)."""
    if not shared.allow_referral:
        raise ProblemError(
            403, "referral_not_consented", detail="She did not agree to referrals for this case."
        )
    if referral_id not in referral_directory():
        raise ProblemError(404, "referral_not_found")
    row = Referral(shared_case_id=shared.id, referral_id=referral_id, referred_by=member_id)
    db.add(row)
    shared.status, shared.status_changed_at = "referred", utcnow()
    await db.flush()
    return row


async def add_note(
    db: AsyncSession,
    shared: SharedCase,
    *,
    author: OrgMember,
    body_ct: bytes,
    wrapped_keys: dict[str, bytes],
) -> CaseNote:
    members = {str(m.id) for m in await orgs.recipients(db, shared.org_id)}
    if not wrapped_keys or not set(wrapped_keys) <= members or str(author.id) not in wrapped_keys:
        raise ProblemError(422, "invalid_recipients")
    note = CaseNote(
        shared_case_id=shared.id,
        author_member_id=author.id,
        body_ct=body_ct,
        wrapped_keys={k: enc(v) for k, v in wrapped_keys.items()},
    )
    db.add(note)
    await db.flush()
    return note


async def list_notes(db: AsyncSession, shared_case_id: uuid.UUID) -> Sequence[CaseNote]:
    rows = await db.scalars(
        select(CaseNote)
        .where(CaseNote.shared_case_id == shared_case_id)
        .order_by(CaseNote.created_at)
    )
    return list(rows)

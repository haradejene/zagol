"""Trusted Circle service (SRS 4.11 FR-CIR-1, 3; ARCHITECTURE section 4).

Invitations: she creates an invitation and shares the link herself. Telegram bots cannot message
someone who has never started the bot, so the server never contacts an invitee: the contact opens
`t.me/<bot>?start=c_<token>` (Telegram) or the phone link (`POST /circle/invitations/accept`) and
accepts. Only accepted contacts receive alerts. At most 5 active (invited or accepted) contacts.

Take-over (FR-CIR-3): one accepted contact with an account and a public key. Her client unwraps the
item keys she selects and re-wraps them to the contact's public key; the server stores only those
wrapped keys and serves a contact exactly the items listed in `takeover_items`.
"""

from __future__ import annotations

import base64
import hashlib
import secrets
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

import nacl.secret
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.rbac import Roles
from app.auth.tokens import identifier_hash, token_hash
from app.core.errors import ProblemError
from app.core.ids import new_id
from app.core.time import utcnow
from app.db.models.circle import TakeoverItem, TrustedContact
from app.db.models.telegram import TelegramLink
from app.db.models.vault import EvidenceItem

INVITE_PREFIX = "c_"  # Telegram /start payload prefix for circle invitations
ACTIVE_STATES = ("invited", "accepted")
MAX_TAKEOVER_ITEMS = 200


# ---------------------------------------------------------------- server-side sealing


def _box(secret_key: bytes) -> nacl.secret.SecretBox:
    return nacl.secret.SecretBox(hashlib.sha256(b"circle:" + secret_key).digest())


def seal_text(value: str, secret_key: bytes) -> bytes:
    return bytes(_box(secret_key).encrypt(value.encode("utf-8")))


def open_text(ct: bytes, secret_key: bytes) -> str:
    return _box(secret_key).decrypt(bytes(ct)).decode("utf-8")


def _invite_hash(key: bytes, token: str) -> bytes:
    return token_hash(key, "circle_invite:" + token)


# ---------------------------------------------------------------- invitations


@dataclass(frozen=True, slots=True)
class Invitation:
    contact: TrustedContact
    token: str
    expires_at: datetime


async def _active_count(db: AsyncSession, user_id: uuid.UUID) -> int:
    n = await db.scalar(
        select(func.count())
        .select_from(TrustedContact)
        .where(TrustedContact.user_id == user_id, TrustedContact.state.in_(ACTIVE_STATES))
    )
    return int(n or 0)


async def create_invitation(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    channel: str,
    phone_e164: str | None,
    alias: str | None,
    label_ct: bytes | None,
    secret_key: bytes,
    pepper: bytes,
    ttl: timedelta,
    max_contacts: int,
) -> Invitation:
    if await _active_count(db, user_id) >= max_contacts:
        raise ProblemError(409, "circle_full", detail=f"At most {max_contacts} trusted contacts.")
    contact_hash = contact_ct = None
    if channel == "phone":
        if not phone_e164:
            raise ProblemError(422, "phone_required")
        contact_hash = identifier_hash(pepper, "circle_phone", phone_e164)
        dup = await db.scalar(
            select(TrustedContact.id).where(
                TrustedContact.user_id == user_id,
                TrustedContact.contact_hash == contact_hash,
                TrustedContact.state.in_(ACTIVE_STATES),
            )
        )
        if dup is not None:
            raise ProblemError(409, "contact_exists")
        contact_ct = seal_text(phone_e164, secret_key)
    token = base64.urlsafe_b64encode(secrets.token_bytes(24)).decode().rstrip("=")
    expires_at = utcnow() + ttl
    row = TrustedContact(
        id=new_id(),
        user_id=user_id,
        channel=channel,
        state="invited",
        invite_hash=_invite_hash(secret_key, token),
        invite_expires_at=expires_at,
        contact_hash=contact_hash,
        contact_ct=contact_ct,
        alias_ct=seal_text(alias, secret_key) if alias else None,
        label_ct=label_ct,
    )
    db.add(row)
    await db.flush()
    return Invitation(row, token, expires_at)


async def _pending_invitation(
    db: AsyncSession, token: str, secret_key: bytes, *, now: datetime
) -> TrustedContact | None:
    row = await db.scalar(
        select(TrustedContact)
        .where(TrustedContact.invite_hash == _invite_hash(secret_key, token))
        .with_for_update()
    )
    if row is None or row.state != "invited":
        return None
    if row.invite_expires_at is None or row.invite_expires_at <= now:
        return None
    return row


def _mark_accepted(row: TrustedContact, now: datetime) -> None:
    row.state = "accepted"
    row.accepted_at = now
    row.invite_hash = None  # one-time
    row.invite_expires_at = None


async def accept_via_telegram(
    db: AsyncSession,
    *,
    token: str,
    telegram_user_id: int,
    chat_id: int,
    secret_key: bytes,
    pepper: bytes,
) -> TrustedContact | None:
    """The contact pressed Start on `t.me/<bot>?start=c_<token>`; the bot may now message them."""
    now = utcnow()
    row = await _pending_invitation(db, token, secret_key, now=now)
    if row is None or row.channel != "telegram":
        return None
    tg_hash = identifier_hash(pepper, "telegram", str(telegram_user_id))
    row.contact_hash = identifier_hash(pepper, "circle_telegram", str(telegram_user_id))
    row.contact_ct = seal_text(str(chat_id), secret_key)
    linked = await db.scalar(
        select(TelegramLink.user_id).where(
            TelegramLink.telegram_user_id_hash == tg_hash, TelegramLink.unlinked_at.is_(None)
        )
    )
    if linked is not None and linked != row.user_id:
        row.contact_user_id = linked
    _mark_accepted(row, now)
    await db.flush()
    return row


async def accept_via_link(
    db: AsyncSession,
    *,
    token: str,
    secret_key: bytes,
    contact_user_id: uuid.UUID | None,
    public_key: bytes | None,
) -> TrustedContact:
    """Phone-link acceptance. A signed-in contact is linked to her account (for take-over)."""
    row = await _pending_invitation(db, token, secret_key, now=utcnow())
    if row is None:
        raise ProblemError(404, "invitation_invalid")
    if row.channel != "phone":
        raise ProblemError(
            409, "use_telegram_bot", detail="Open the Telegram link and press Start."
        )
    if contact_user_id is not None:
        if contact_user_id == row.user_id:
            raise ProblemError(409, "cannot_add_self")
        row.contact_user_id = contact_user_id
        row.contact_public_key = public_key
    _mark_accepted(row, utcnow())
    await db.flush()
    return row


async def list_contacts(db: AsyncSession, user_id: uuid.UUID) -> list[tuple[TrustedContact, int]]:
    counts = (
        select(TakeoverItem.contact_id, func.count().label("n"))
        .group_by(TakeoverItem.contact_id)
        .subquery()
    )
    rows = await db.execute(
        select(TrustedContact, func.coalesce(counts.c.n, 0))
        .outerjoin(counts, counts.c.contact_id == TrustedContact.id)
        .where(TrustedContact.user_id == user_id, TrustedContact.state.in_(ACTIVE_STATES))
        .order_by(TrustedContact.created_at)
    )
    return [(c, int(n)) for c, n in rows.all()]


async def _owned_contact(
    db: AsyncSession, user_id: uuid.UUID, contact_id: uuid.UUID
) -> TrustedContact:
    row = await db.scalar(
        select(TrustedContact).where(
            TrustedContact.id == contact_id,
            TrustedContact.user_id == user_id,
            TrustedContact.state.in_(ACTIVE_STATES),
        )
    )
    if row is None:
        raise ProblemError(404, "contact_not_found")
    return row


async def revoke_contact(db: AsyncSession, *, user_id: uuid.UUID, contact_id: uuid.UUID) -> None:
    """Remove a contact: wipes the delivery address and every take-over grant at once."""
    row = await _owned_contact(db, user_id, contact_id)
    await db.execute(delete(TakeoverItem).where(TakeoverItem.contact_id == row.id))
    row.state = "revoked"
    row.revoked_at = utcnow()
    row.invite_hash = row.contact_ct = row.alias_ct = row.contact_public_key = None
    row.contact_hash = None
    row.contact_user_id = None
    await db.flush()


async def set_contact_public_key(
    db: AsyncSession, *, contact_user_id: uuid.UUID, contact_id: uuid.UUID, public_key: bytes
) -> None:
    """A signed-in contact registers the X25519 key she can re-wrap item keys to."""
    res = await db.execute(
        update(TrustedContact)
        .where(
            TrustedContact.id == contact_id,
            TrustedContact.contact_user_id == contact_user_id,
            TrustedContact.state == "accepted",
        )
        .values(contact_public_key=public_key)
    )
    if not getattr(res, "rowcount", 0):
        raise ProblemError(404, "contact_not_found")


async def accepted_contacts(db: AsyncSession, user_id: uuid.UUID) -> list[TrustedContact]:
    rows = await db.scalars(
        select(TrustedContact)
        .where(TrustedContact.user_id == user_id, TrustedContact.state == "accepted")
        .order_by(TrustedContact.channel.desc())  # telegram before phone
    )
    return list(rows)


# ---------------------------------------------------------------- take-over


async def grant_takeover(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    contact_id: uuid.UUID,
    items: Sequence[tuple[uuid.UUID, bytes]],
) -> int:
    contact = await _owned_contact(db, user_id, contact_id)
    if contact.state != "accepted" or contact.contact_user_id is None:
        raise ProblemError(409, "contact_cannot_take_over", detail="The contact needs an account.")
    if contact.contact_public_key is None:
        raise ProblemError(409, "contact_key_missing")
    other = await db.scalar(
        select(TakeoverItem.contact_id).where(
            TakeoverItem.user_id == user_id, TakeoverItem.contact_id != contact_id
        )
    )
    if other is not None:
        raise ProblemError(409, "takeover_held_by_other", detail="Only one contact can take over.")
    ids = [i for i, _ in items]
    if len(set(ids)) != len(ids):
        raise ProblemError(422, "duplicate_items")
    owned = set(
        await db.scalars(
            select(EvidenceItem.id).where(EvidenceItem.user_id == user_id, EvidenceItem.id.in_(ids))
        )
    )
    if owned != set(ids):
        raise ProblemError(404, "item_not_found")
    existing = set(
        await db.scalars(
            select(TakeoverItem.item_id).where(
                TakeoverItem.contact_id == contact_id, TakeoverItem.item_id.in_(ids)
            )
        )
    )
    total = await db.scalar(
        select(func.count()).select_from(TakeoverItem).where(TakeoverItem.contact_id == contact_id)
    )
    if int(total or 0) + len(set(ids) - existing) > MAX_TAKEOVER_ITEMS:
        raise ProblemError(422, "too_many_items")
    for item_id, wrapped in items:
        if item_id in existing:
            await db.execute(
                update(TakeoverItem)
                .where(TakeoverItem.contact_id == contact_id, TakeoverItem.item_id == item_id)
                .values(wrapped_item_key=wrapped)
            )
        else:
            db.add(
                TakeoverItem(
                    id=new_id(),
                    contact_id=contact_id,
                    user_id=user_id,
                    item_id=item_id,
                    wrapped_item_key=wrapped,
                )
            )
    await db.flush()
    return len(items)


async def revoke_takeover(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    contact_id: uuid.UUID,
    item_ids: Sequence[uuid.UUID] | None,
) -> int:
    await _owned_contact(db, user_id, contact_id)
    stmt = delete(TakeoverItem).where(
        TakeoverItem.user_id == user_id, TakeoverItem.contact_id == contact_id
    )
    if item_ids is not None:
        stmt = stmt.where(TakeoverItem.item_id.in_(item_ids))
    res = await db.execute(stmt)
    return int(getattr(res, "rowcount", 0) or 0)


async def granted_items(
    db: AsyncSession, *, contact_user_id: uuid.UUID, owner_id: uuid.UUID
) -> list[tuple[EvidenceItem, bytes]]:
    rows = await db.execute(
        select(EvidenceItem, TakeoverItem.wrapped_item_key)
        .join(TakeoverItem, TakeoverItem.item_id == EvidenceItem.id)
        .join(TrustedContact, TrustedContact.id == TakeoverItem.contact_id)
        .where(
            TakeoverItem.user_id == owner_id,
            TrustedContact.contact_user_id == contact_user_id,
            TrustedContact.state == "accepted",
        )
        .order_by(EvidenceItem.case_id, EvidenceItem.seq)
    )
    return [(i, bytes(k)) for i, k in rows.all()]


async def granted_item(
    db: AsyncSession, *, contact_user_id: uuid.UUID, owner_id: uuid.UUID, item_id: uuid.UUID
) -> EvidenceItem:
    """Scope check for a contact: 404 (not 403) for anything she did not select."""
    item = await db.scalar(
        select(EvidenceItem)
        .join(TakeoverItem, TakeoverItem.item_id == EvidenceItem.id)
        .join(TrustedContact, TrustedContact.id == TakeoverItem.contact_id)
        .where(
            EvidenceItem.id == item_id,
            TakeoverItem.user_id == owner_id,
            TrustedContact.contact_user_id == contact_user_id,
            TrustedContact.state == "accepted",
        )
    )
    if item is None:
        raise ProblemError(404, "item_not_found")
    return item


# ---------------------------------------------------------------- roles and deletion


async def circle_roles(db: AsyncSession, user_id: uuid.UUID) -> Roles:
    """`RoleResolver`: users who accepted this user as a trusted contact (S13 adds org roles)."""
    owners = await db.scalars(
        select(TrustedContact.user_id).where(
            TrustedContact.contact_user_id == user_id, TrustedContact.state == "accepted"
        )
    )
    return Roles(trusted_for=frozenset(owners))


async def delete_circle_memberships(db: AsyncSession, user_id: uuid.UUID) -> int:
    """Deletion hook: when a contact deletes her account, her take-over access ends with it."""
    ids = list(
        await db.scalars(select(TrustedContact.id).where(TrustedContact.contact_user_id == user_id))
    )
    if ids:
        await db.execute(delete(TakeoverItem).where(TakeoverItem.contact_id.in_(ids)))
    return len(ids)

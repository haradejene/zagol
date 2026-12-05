"""Secure in-case thread between her and the organisation (FR-SUB-5).

Each message is encrypted by the sender's client with a fresh key; `wrapped_keys` maps each
recipient to that key sealed to their public key: `"survivor"` -> the per-share thread key
(`shared_cases.thread_public_key`, whose private half is wrapped to HER key), and member ids ->
member keys. The server stores ciphertext only and hands each reader the key wrapped for them.
In anonymous mode the org only ever sees the case code and the thread key, never her account.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.advocate import orgs
from app.advocate.codec import enc
from app.core.errors import ProblemError
from app.db.models import CaseMessage, SharedCase

SURVIVOR = "survivor"
Sender = Literal["survivor", "advocate"]
MAX_MESSAGES = 500


async def post(
    db: AsyncSession,
    shared: SharedCase,
    *,
    sender: Sender,
    sender_member_id: uuid.UUID | None,
    body_ct: bytes,
    wrapped_keys: dict[str, bytes],
) -> CaseMessage:
    if shared.status in ("draft", "withdrawn"):
        raise ProblemError(409, "thread_closed")
    members = {str(m.id) for m in await orgs.recipients(db, shared.org_id)}
    allowed = members | {SURVIVOR}
    if SURVIVOR not in wrapped_keys or not set(wrapped_keys) <= allowed:
        raise ProblemError(422, "invalid_recipients")
    if sender == "survivor" and not members & set(wrapped_keys):
        raise ProblemError(422, "invalid_recipients")
    if sender_member_id is not None and str(sender_member_id) not in wrapped_keys:
        raise ProblemError(422, "invalid_recipients")
    msg = CaseMessage(
        shared_case_id=shared.id,
        sender=sender,
        sender_member_id=sender_member_id,
        body_ct=body_ct,
        wrapped_keys={k: enc(v) for k, v in wrapped_keys.items()},
    )
    db.add(msg)
    await db.flush()
    return msg


async def messages(db: AsyncSession, shared_case_id: uuid.UUID) -> Sequence[CaseMessage]:
    rows = await db.scalars(
        select(CaseMessage)
        .where(CaseMessage.shared_case_id == shared_case_id)
        .order_by(CaseMessage.sent_at, CaseMessage.id)
        .limit(MAX_MESSAGES)
    )
    return list(rows)


def key_for(msg: CaseMessage, reader: str) -> str | None:
    return msg.wrapped_keys.get(reader)

"""Photo Shield service: hash registration, similarity checks, and group blocklist opt-in."""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.tokens import identifier_hash
from app.core.errors import ProblemError
from app.core.ids import new_id
from app.db.models.photo import GroupBlocklist, ProtectedHash
from app.photo.hashes import (
    DEFAULT_HAMMING_THRESHOLD,
    HashAlgo,
    hamming_distance,
    parse_hash_hex,
    similarity_score,
)


@dataclass(frozen=True, slots=True)
class HashMatch:
    hash_id: uuid.UUID
    algo: str
    distance: int
    similarity: float


@dataclass(frozen=True, slots=True)
class CheckOutcome:
    matched: bool
    best_similarity: float
    min_distance: int | None
    matches: tuple[HashMatch, ...]


async def register_hash(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    algo: HashAlgo,
    hash_hex: str,
    label_ct: bytes | None = None,
    share_with_groups: bool = False,
) -> ProtectedHash:
    raw = parse_hash_hex(hash_hex, algo)
    row = ProtectedHash(
        id=new_id(),
        user_id=user_id,
        algo=algo,
        hash=raw,
        label_ct=label_ct,
        share_with_groups=share_with_groups,
    )
    db.add(row)
    await db.flush()
    return row


async def list_hashes(db: AsyncSession, *, user_id: uuid.UUID) -> list[ProtectedHash]:
    rows = await db.execute(
        select(ProtectedHash)
        .where(ProtectedHash.user_id == user_id)
        .order_by(ProtectedHash.created_at.desc())
    )
    return list(rows.scalars())


async def delete_hash(db: AsyncSession, *, user_id: uuid.UUID, hash_id: uuid.UUID) -> None:
    res = await db.execute(
        delete(ProtectedHash).where(ProtectedHash.id == hash_id, ProtectedHash.user_id == user_id)
    )
    if not getattr(res, "rowcount", 0):
        raise ProblemError(404, "hash_not_found")


async def check_hash(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    algo: HashAlgo,
    hash_hex: str,
    threshold: int | None = None,
) -> CheckOutcome:
    probe = parse_hash_hex(hash_hex, algo)
    max_dist = threshold if threshold is not None else DEFAULT_HAMMING_THRESHOLD[algo]
    total_bits = len(probe) * 8

    rows = await db.execute(
        select(ProtectedHash).where(ProtectedHash.user_id == user_id, ProtectedHash.algo == algo)
    )
    matches: list[HashMatch] = []
    for row in rows.scalars():
        dist = hamming_distance(probe, bytes(row.hash))
        if dist <= max_dist:
            matches.append(
                HashMatch(
                    hash_id=row.id,
                    algo=row.algo,
                    distance=dist,
                    similarity=similarity_score(dist, total_bits),
                )
            )
    matches.sort(key=lambda m: m.distance)
    return CheckOutcome(
        matched=bool(matches),
        best_similarity=matches[0].similarity if matches else 0.0,
        min_distance=matches[0].distance if matches else None,
        matches=tuple(matches),
    )


async def set_group_blocklist(
    db: AsyncSession,
    *,
    pepper: bytes,
    chat_id: int,
    created_by: uuid.UUID,
    enabled: bool = True,
) -> GroupBlocklist:
    """Opt a Telegram group in/out of group Hash-Shield (FR-TG-8, FR-HSH-9)."""
    chat_hash = identifier_hash(pepper, "tg_group", str(chat_id))
    existing = await db.scalar(
        select(GroupBlocklist).where(GroupBlocklist.telegram_chat_id_hash == chat_hash)
    )
    if existing is not None:
        existing.enabled = enabled
        await db.flush()
        return existing
    entry = GroupBlocklist(
        id=new_id(),
        telegram_chat_id_hash=chat_hash,
        enabled=enabled,
        created_by=created_by,
    )
    db.add(entry)
    await db.flush()
    return entry

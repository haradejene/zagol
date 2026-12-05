"""Evidence hash chain (ARCHITECTURE section 5, FR-EVD-2, plan 000 decision 5).

Canonical rule:
    chain_hash_0 = genesis_hash(case_id)
    chain_hash_n = SHA-256(chain_hash_{n-1} || "|" || item_hash || "|" || utc_ms(captured_at))
where hashes are 64 lowercase hex characters and `captured_at` is RFC 3339 UTC with milliseconds.
"""

from __future__ import annotations

import hashlib
import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from app.core.time import ensure_utc
from app.vault.crypto import constant_time_equal

SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")


def format_utc_ms(dt: datetime) -> str:
    """Format an aware UTC timestamp canonically as `YYYY-MM-DDTHH:MM:SS.mmmZ`."""
    return ensure_utc(dt).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def genesis_hash(case_id: uuid.UUID) -> str:
    """Compute the deterministic case-specific genesis hash `chain_hash_0`."""
    return hashlib.sha256(b"zagol-chain-genesis-v1:" + case_id.bytes).hexdigest()


def compute_chain_hash(prev_chain_hash: str, item_hash: str, captured_at: datetime) -> str:
    """Compute `SHA-256(chain_hash_{n-1} || item_hash || captured_at)` with canonical encoding."""
    if not SHA256_HEX_RE.match(prev_chain_hash):
        raise ValueError("prev_chain_hash must be 64 lowercase hex chars")
    if not SHA256_HEX_RE.match(item_hash):
        raise ValueError("item_hash must be 64 lowercase hex chars")
    payload = f"{prev_chain_hash}|{item_hash}|{format_utc_ms(captured_at)}".encode("ascii")
    return hashlib.sha256(payload).hexdigest()


@dataclass(frozen=True, slots=True)
class ChainEntry:
    seq: int
    item_id: uuid.UUID
    item_hash: str
    prev_chain_hash: str
    chain_hash: str
    captured_at: datetime


@dataclass(frozen=True, slots=True)
class ChainVerifyResult:
    valid: bool
    broken_seq: int | None = None
    reason: str | None = None


def verify_chain(
    genesis: str,
    entries: Sequence[ChainEntry],
    *,
    expected_last_hash: str | None = None,
    expected_count: int | None = None,
) -> ChainVerifyResult:
    """Verify monotonic sequence links and recomputed SHA-256 chain hashes.

    Returns `valid=True` when empty (unless `expected_count`/`expected_last_hash` indicates
    truncation) or unbroken; otherwise identifies the earliest `broken_seq`.
    """
    if not SHA256_HEX_RE.match(genesis):
        return ChainVerifyResult(valid=False, broken_seq=1, reason="invalid_genesis_hash")

    expected_prev = genesis
    for expected_seq, entry in enumerate(entries, start=1):
        if entry.seq != expected_seq:
            return ChainVerifyResult(
                valid=False,
                broken_seq=expected_seq,
                reason="sequence_gap_or_reorder",
            )
        if not constant_time_equal(entry.prev_chain_hash, expected_prev):
            return ChainVerifyResult(
                valid=False,
                broken_seq=entry.seq,
                reason="prev_chain_hash_mismatch",
            )
        try:
            recomputed = compute_chain_hash(expected_prev, entry.item_hash, entry.captured_at)
        except ValueError:
            return ChainVerifyResult(
                valid=False,
                broken_seq=entry.seq,
                reason="malformed_hash_or_timestamp",
            )
        if not constant_time_equal(entry.chain_hash, recomputed):
            return ChainVerifyResult(
                valid=False,
                broken_seq=entry.seq,
                reason="chain_hash_mismatch",
            )
        expected_prev = entry.chain_hash

    if expected_count is not None and len(entries) != expected_count:
        return ChainVerifyResult(
            valid=False,
            broken_seq=len(entries) + 1,
            reason="item_count_mismatch",
        )
    if expected_last_hash is not None and not constant_time_equal(
        expected_prev, expected_last_hash
    ):
        return ChainVerifyResult(
            valid=False,
            broken_seq=len(entries) + 1 if entries else 1,
            reason="head_hash_mismatch",
        )

    return ChainVerifyResult(valid=True)

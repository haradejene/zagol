"""Pack verification without plaintext (ARCHITECTURE 5, FR-EVD-8).

Checks, each reported separately so a reader sees what failed:
- `signature_valid`: the manifest is byte-for-byte what the server signed (any edit fails);
- `chain_valid` + `broken_seq`: genesis matches the case, every chain hash recomputes, sequence is
  gap-free and the count and final hash match (a removed, inserted, edited or reordered item
  fails at a precise seq);
- `receipts_valid`: every item has a server receipt over (case, seq, chain hash, received time).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.core.time import ensure_utc
from app.vault.chain import ChainEntry, format_utc_ms, genesis_hash, verify_chain
from app.vault.crypto import key_id_for, verify_signature
from app.vault.packs import MANIFEST_KIND, manifest_signing_bytes, verification_code
from app.vault.receipts import ReceiptPayload, verify_receipt


@dataclass(frozen=True, slots=True)
class VerifyReport:
    signature_valid: bool
    chain_valid: bool
    receipts_valid: bool
    broken_seq: int | None
    reason: str | None
    signer_key_id: str
    issued_at: str | None
    item_count: int
    code: str | None

    @property
    def valid(self) -> bool:
        return self.signature_valid and self.chain_valid and self.receipts_valid


def _ts(value: Any) -> datetime:
    if not isinstance(value, str):
        raise ValueError("timestamp")
    return ensure_utc(datetime.fromisoformat(value.replace("Z", "+00:00")))


def _canonical_ts(value: Any) -> str | None:
    try:
        return format_utc_ms(_ts(value))
    except (TypeError, ValueError):
        return None


def verify_manifest(manifest: dict[str, Any], signature: bytes, verify_key: bytes) -> VerifyReport:
    key_id = key_id_for(verify_key)
    sig_ok = manifest.get("key_id") == key_id and verify_signature(
        verify_key, manifest_signing_bytes(manifest), signature
    )
    items = manifest.get("items")
    count = manifest.get("item_count")
    final = manifest.get("final_chain_hash")
    issued = _canonical_ts(manifest.get("issued_at"))  # never echo arbitrary uploaded text
    code: str | None = None
    if isinstance(final, str) and len(final) == 64 and len(signature) == 64:
        try:
            code = verification_code(final, signature)
        except ValueError:
            code = None

    def fail(reason: str, seq: int | None = None) -> VerifyReport:
        return VerifyReport(sig_ok, False, False, seq, reason, key_id, issued,
                            len(items) if isinstance(items, list) else 0, code)  # fmt: skip

    if manifest.get("kind") != MANIFEST_KIND or not isinstance(items, list):
        return fail("malformed_manifest")
    try:
        case_id = uuid.UUID(str(manifest.get("case_id")))
        entries = [
            ChainEntry(
                seq=int(e["seq"]),
                item_id=uuid.UUID(int=0),
                item_hash=str(e["item_hash"]),
                prev_chain_hash=str(e["prev_chain_hash"]),
                chain_hash=str(e["chain_hash"]),
                captured_at=_ts(e["captured_at"]),
            )
            for e in items
        ]
    except (KeyError, TypeError, ValueError):
        return fail("malformed_manifest")
    if manifest.get("genesis_hash") != genesis_hash(case_id):
        return fail("genesis_mismatch", 1)

    chain = verify_chain(
        genesis_hash(case_id),
        entries,
        expected_last_hash=final if isinstance(final, str) else None,
        expected_count=count if isinstance(count, int) else None,
    )

    receipts_ok = True
    for e, entry in zip(items, entries, strict=True):
        try:
            payload = ReceiptPayload(
                case_id=case_id,
                seq=entry.seq,
                chain_hash=entry.chain_hash,
                received_at=_ts(e.get("received_at")),
                signature=bytes.fromhex(str(e.get("receipt_sig") or "")),
                key_id=str(e.get("receipt_key_id") or ""),
            )
        except (TypeError, ValueError):
            receipts_ok = False
            break
        if not verify_receipt(verify_key, payload):
            receipts_ok = False
            break

    return VerifyReport(
        signature_valid=sig_ok,
        chain_valid=chain.valid,
        receipts_valid=receipts_ok,
        broken_seq=chain.broken_seq,
        reason=chain.reason,
        signer_key_id=key_id,
        issued_at=issued,
        item_count=len(entries),
        code=code,
    )

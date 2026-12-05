"""Server-signed Ed25519 receipts over `(case_id, seq, chain_hash, received_at)`."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime

from nacl.signing import SigningKey

from app.vault.chain import SHA256_HEX_RE, format_utc_ms
from app.vault.crypto import key_id_for, sign_bytes, verify_signature


@dataclass(frozen=True, slots=True)
class ReceiptPayload:
    case_id: uuid.UUID
    seq: int
    chain_hash: str
    received_at: datetime
    signature: bytes
    key_id: str


def canonical_receipt_bytes(
    case_id: uuid.UUID,
    seq: int,
    chain_hash: str,
    received_at: datetime,
) -> bytes:
    """Serialize `(case_id, seq, chain_hash, received_at)` unambiguously for Ed25519 signing."""
    if seq < 1:
        raise ValueError("seq must be >= 1")
    if not SHA256_HEX_RE.match(chain_hash):
        raise ValueError("chain_hash must be 64 lowercase hex chars")
    return (
        b"zagol-receipt-v1:"
        + case_id.bytes
        + seq.to_bytes(8, "big")
        + bytes.fromhex(chain_hash)
        + format_utc_ms(received_at).encode("ascii")
    )


def issue_receipt(
    key: SigningKey,
    *,
    case_id: uuid.UUID,
    seq: int,
    chain_hash: str,
    received_at: datetime,
) -> ReceiptPayload:
    """Sign a canonical chain receipt with the server's Ed25519 key."""
    payload = canonical_receipt_bytes(case_id, seq, chain_hash, received_at)
    sig = sign_bytes(key, payload)
    return ReceiptPayload(
        case_id=case_id,
        seq=seq,
        chain_hash=chain_hash,
        received_at=received_at,
        signature=sig,
        key_id=key_id_for(bytes(key.verify_key)),
    )


def verify_receipt(verify_key_bytes: bytes, receipt: ReceiptPayload) -> bool:
    """Verify a server-signed receipt against `verify_key_bytes`."""
    try:
        payload = canonical_receipt_bytes(
            receipt.case_id, receipt.seq, receipt.chain_hash, receipt.received_at
        )
    except ValueError:
        return False
    if receipt.key_id != key_id_for(verify_key_bytes):
        return False
    return verify_signature(verify_key_bytes, payload, receipt.signature)

"""Evidence pack manifests and verification codes (ARCHITECTURE 5, SRS FR-EVD-7/8).

Manifest (metadata only, never content): case id, genesis hash, per item (seq, item_hash,
captured_at, prev/chain hash, receipt time + signature, category, severity), final chain hash,
item count, case risk summary, issue time, signer key id. The server signs
`b"zagol-manifest-v1:" + canonical_json(manifest)` with its Ed25519 key.

`verification_code` = Crockford base32 of the first 10 bytes of
`SHA-256(final_chain_hash_bytes || manifest_signature)` (16 chars) plus one check character
(weighted sum mod 32), shown as `XXXX-XXXX-XXXX-XXXX-C`.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Sequence
from datetime import datetime
from typing import Any, Final

from nacl.signing import SigningKey

from app.ai.reasons import Severity
from app.ai.risk import ItemMeta, score_case
from app.core.time import utcnow
from app.db.models import ChainReceipt, EvidenceItem
from app.vault.chain import format_utc_ms
from app.vault.crypto import key_id_for, sign_bytes

MANIFEST_VERSION: Final = 1
MANIFEST_KIND: Final = "zagol-pack-manifest"
_SIG_PREFIX: Final = b"zagol-manifest-v1:"
ALPHABET: Final = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"  # Crockford base32 (no I, L, O, U)


def canonical_json(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def manifest_signing_bytes(manifest: dict[str, Any]) -> bytes:
    return _SIG_PREFIX + canonical_json(manifest)


def _b32(data: bytes) -> str:
    bits = int.from_bytes(data, "big")
    n = len(data) * 8 // 5
    return "".join(ALPHABET[(bits >> (5 * (n - 1 - i))) & 31] for i in range(n))


def _check_char(body: str) -> str:
    total = sum((i + 1) * ALPHABET.index(c) for i, c in enumerate(body))
    return ALPHABET[total % 32]


def verification_code(final_chain_hash: str, signature: bytes) -> str:
    digest = hashlib.sha256(bytes.fromhex(final_chain_hash) + signature).digest()[:10]
    body = _b32(digest)
    groups = "-".join(body[i : i + 4] for i in range(0, 16, 4))
    return f"{groups}-{_check_char(body)}"


def normalise_code(code: str) -> str | None:
    """Canonical form, or None if malformed or the check character is wrong (typo guard)."""
    raw = code.upper().replace("-", "").replace(" ", "")
    raw = raw.replace("O", "0").replace("I", "1").replace("L", "1")
    if len(raw) != 17 or any(c not in ALPHABET for c in raw):
        return None
    body, check = raw[:16], raw[16]
    if _check_char(body) != check:
        return None
    return "-".join(body[i : i + 4] for i in range(0, 16, 4)) + f"-{check}"


def _severity(name: str) -> Severity:
    try:
        return Severity[name.upper()]
    except KeyError:
        return Severity.NONE


def build_manifest(
    *,
    case_id: uuid.UUID,
    genesis_hash: str,
    items: Sequence[EvidenceItem],
    receipts: Sequence[ChainReceipt],
    key_id: str,
    issued_at: datetime | None = None,
) -> dict[str, Any]:
    by_seq = {r.seq: r for r in receipts}
    at = issued_at or utcnow()
    entries: list[dict[str, Any]] = []
    for it in sorted(items, key=lambda i: i.seq):
        rc = by_seq.get(it.seq)
        entries.append(
            {
                "seq": it.seq,
                "item_hash": it.item_hash,
                "captured_at": format_utc_ms(it.captured_at),
                "prev_chain_hash": it.prev_chain_hash,
                "chain_hash": it.chain_hash,
                "category": it.category,
                "severity": it.severity,
                "received_at": format_utc_ms(rc.received_at) if rc else None,
                "receipt_sig": rc.signature.hex() if rc else None,
                "receipt_key_id": rc.key_id if rc else None,
            }
        )
    risk = score_case(
        [
            ItemMeta(at=i.captured_at, severity=_severity(i.severity),
                     reason_codes=frozenset(i.reason_codes))
            for i in items
        ],
        now=at,
    )  # fmt: skip
    return {
        "v": MANIFEST_VERSION,
        "kind": MANIFEST_KIND,
        "case_id": str(case_id),
        "genesis_hash": genesis_hash,
        "item_count": len(entries),
        "final_chain_hash": entries[-1]["chain_hash"] if entries else genesis_hash,
        "items": entries,
        "risk": {"score": risk.score, "band": risk.band, "suggestion": True},
        "issued_at": format_utc_ms(at),
        "key_id": key_id,
    }


def sign_manifest(key: SigningKey, manifest: dict[str, Any]) -> tuple[bytes, str]:
    """Return (signature, verification_code)."""
    if manifest.get("key_id") != key_id_for(bytes(key.verify_key)):
        raise ValueError("manifest key_id does not match the signing key")
    sig = sign_bytes(key, manifest_signing_bytes(manifest))
    return sig, verification_code(manifest["final_chain_hash"], sig)

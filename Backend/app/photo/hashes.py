"""Perceptual hash parsing and Hamming distance similarity (SRS FR-HSH-1..5)."""

from __future__ import annotations

from typing import Final, Literal

HashAlgo = Literal["dhash", "pdq"]

ALGO_HEX_LEN: Final[dict[str, int]] = {
    "dhash": 16,  # 64-bit dHash
    "pdq": 64,  # 256-bit PDQ
}
DEFAULT_HAMMING_THRESHOLD: Final[dict[str, int]] = {
    "dhash": 10,
    "pdq": 31,
}


def parse_hash_hex(hash_hex: str, algo: HashAlgo) -> bytes:
    """Validate and decode a hex perceptual hash; never accepts raw image bytes."""
    cleaned = hash_hex.strip().lower()
    expected = ALGO_HEX_LEN[algo]
    if len(cleaned) != expected:
        raise ValueError(f"{algo} requires {expected} hex characters")
    try:
        return bytes.fromhex(cleaned)
    except ValueError as exc:
        raise ValueError("hash_hex must be valid hexadecimal") from exc


def hamming_distance(a: bytes, b: bytes) -> int:
    if len(a) != len(b):
        raise ValueError("hash lengths must match")
    return sum((x ^ y).bit_count() for x, y in zip(a, b, strict=True))


def similarity_score(distance: int, total_bits: int) -> float:
    if total_bits <= 0:
        return 0.0
    return round(max(0.0, 1.0 - (distance / total_bits)), 4)

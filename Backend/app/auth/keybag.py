"""Key bag API models and storage (ARCHITECTURE section 5, plan 000 G7).

The server stores only public keys and *wrapped* private keys; it cannot unwrap them. Every key
bag has two slots of identical shape: the primary and an alternate. The alternate is either a
decoy vault's key (duress PIN, FR-SAF-4) or client-generated filler, so no response reveals
whether a decoy exists. See docs/CRYPTO_CONTRACT.md.
"""

from __future__ import annotations

import base64
import binascii
from typing import Annotated, Any

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, PlainSerializer

MAX_WRAPPED = 512


def _b64(value: object) -> bytes:
    if isinstance(value, bytes):
        return value
    if not isinstance(value, str):
        raise ValueError("expected base64url string")
    try:
        return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    except (binascii.Error, ValueError) as exc:
        raise ValueError("invalid base64url") from exc


def _enc(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode().rstrip("=")


B64 = Annotated[bytes, BeforeValidator(_b64), PlainSerializer(_enc, return_type=str)]


class KdfParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    alg: str = Field(pattern=r"^argon2id13$")
    opslimit: int = Field(ge=1, le=64)
    memlimit: int = Field(ge=8192, le=1_073_741_824)
    salt: str = Field(min_length=16, max_length=64, pattern=r"^[A-Za-z0-9_\-]+$")


class KeySlot(BaseModel):
    public_key: B64
    wrapped_private_key: B64
    kdf_params: KdfParams

    def model_post_init(self, _ctx: Any) -> None:
        if len(self.public_key) != 32:
            raise ValueError("public_key must be 32 bytes (X25519)")
        if not 40 <= len(self.wrapped_private_key) <= MAX_WRAPPED:
            raise ValueError("wrapped_private_key size out of range")


class KeyBagIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    primary: KeySlot
    alternate: KeySlot
    recovery_wrapped_private_key: B64 | None = None
    expected_version: int = Field(
        ge=0, description="0 to create; otherwise the current version (optimistic lock)."
    )


class KeyBagOut(BaseModel):
    primary: KeySlot
    alternate: KeySlot
    recovery_wrapped_private_key: B64 | None
    version: int

"""Libsodium (PyNaCl) cryptographic helpers for the zero-knowledge vault (ARCHITECTURE section 5).

Rules:
- Libsodium primitives only (XChaCha20-Poly1305 AEAD, X25519 SealedBox, Ed25519 signing).
- Constant-time comparisons for digests/signatures/tokens.
- Best-effort memory zeroization on mutable key buffers.
- AAD binds ciphertext to `(item_id, case_id, user_id)` (plan 000 decision 5 / CRYPTO_CONTRACT §5).
"""

from __future__ import annotations

import base64
import binascii
import ctypes
import hashlib
import hmac
import os
import uuid
from pathlib import Path
from typing import Final

from nacl.bindings import (
    crypto_aead_xchacha20poly1305_ietf_decrypt,
    crypto_aead_xchacha20poly1305_ietf_encrypt,
    crypto_aead_xchacha20poly1305_ietf_KEYBYTES,
    crypto_aead_xchacha20poly1305_ietf_NPUBBYTES,
)
from nacl.exceptions import BadSignatureError, CryptoError
from nacl.public import PrivateKey, PublicKey, SealedBox
from nacl.signing import SigningKey, VerifyKey

from app.core.settings import Settings

ITEM_KEY_BYTES: Final[int] = crypto_aead_xchacha20poly1305_ietf_KEYBYTES
AEAD_NONCE_BYTES: Final[int] = crypto_aead_xchacha20poly1305_ietf_NPUBBYTES
SEALED_BOX_OVERHEAD: Final[int] = 48
_DEV_SIGNING_SEED: Final[bytes] = hashlib.sha256(
    b"zagol-dev-only-receipt-signing-key-not-for-prod"
).digest()


class VaultCryptoError(Exception):
    """Raised on malformed keys, failed AEAD/sealed-box decryption, or bad signatures."""


def zeroize(buf: bytearray) -> None:
    """Overwrite a mutable byte buffer with zeros in place."""
    if not buf:
        return
    arr = (ctypes.c_char * len(buf)).from_buffer(buf)
    ctypes.memset(arr, 0, len(buf))


def constant_time_equal(a: bytes | str, b: bytes | str) -> bool:
    """Constant-time equality check over bytes or UTF-8 strings."""
    a_b = a.encode("utf-8") if isinstance(a, str) else a
    b_b = b.encode("utf-8") if isinstance(b, str) else b
    return hmac.compare_digest(a_b, b_b)


def build_item_aad(item_id: uuid.UUID, case_id: uuid.UUID, user_id: uuid.UUID) -> bytes:
    """Bind ciphertext to `(item_id, case_id, user_id)` using canonical 16B UUID representations."""
    return b"zagol-item-aad-v1:" + item_id.bytes + case_id.bytes + user_id.bytes


def generate_item_key() -> bytes:
    """Generate a random 32-byte item encryption key from OS CSPRNG."""
    return os.urandom(ITEM_KEY_BYTES)


def generate_x25519_keypair() -> tuple[bytes, bytes]:
    """Return `(public_key, private_key)` as raw 32-byte X25519 values."""
    sk = PrivateKey.generate()
    return bytes(sk.public_key), bytes(sk)


def aead_encrypt(
    plaintext: bytes,
    *,
    aad: bytes,
    key: bytes,
    nonce: bytes | None = None,
) -> bytes:
    """Encrypt with XChaCha20-Poly1305 and return `nonce(24B) || ciphertext_with_tag`."""
    if len(key) != ITEM_KEY_BYTES:
        raise VaultCryptoError("invalid item key length")
    nonce_bytes = os.urandom(AEAD_NONCE_BYTES) if nonce is None else nonce
    if len(nonce_bytes) != AEAD_NONCE_BYTES:
        raise VaultCryptoError("invalid AEAD nonce length")
    ct = crypto_aead_xchacha20poly1305_ietf_encrypt(plaintext, aad, nonce_bytes, key)
    return nonce_bytes + ct


def aead_decrypt(blob: bytes, *, aad: bytes, key: bytes) -> bytes:
    """Decrypt a `nonce(24B) || ciphertext_with_tag` payload under XChaCha20-Poly1305."""
    if len(key) != ITEM_KEY_BYTES:
        raise VaultCryptoError("invalid item key length")
    if len(blob) < AEAD_NONCE_BYTES + 16:
        raise VaultCryptoError("ciphertext too short")
    nonce_bytes = blob[:AEAD_NONCE_BYTES]
    ct = blob[AEAD_NONCE_BYTES:]
    try:
        return crypto_aead_xchacha20poly1305_ietf_decrypt(ct, aad, nonce_bytes, key)
    except CryptoError as exc:
        raise VaultCryptoError("AEAD decryption failed") from exc


def seal_to_public_key(plaintext: bytes, public_key: bytes) -> bytes:
    """Seal short secrets (e.g. an item key) to an X25519 public key using libsodium SealedBox."""
    if len(public_key) != 32:
        raise VaultCryptoError("X25519 public key must be 32 bytes")
    box = SealedBox(PublicKey(public_key))
    return bytes(box.encrypt(plaintext))


def unseal_with_keypair(sealed: bytes, *, public_key: bytes, private_key: bytes) -> bytes:
    """Open a libsodium SealedBox using the recipient X25519 private key."""
    if len(public_key) != 32 or len(private_key) != 32:
        raise VaultCryptoError("X25519 keys must be 32 bytes")
    if len(sealed) < SEALED_BOX_OVERHEAD:
        raise VaultCryptoError("sealed box payload too short")
    sk = PrivateKey(private_key)
    if not constant_time_equal(bytes(sk.public_key), public_key):
        raise VaultCryptoError("public key does not match private key")
    try:
        return bytes(SealedBox(sk).decrypt(sealed))
    except CryptoError as exc:
        raise VaultCryptoError("sealed box decryption failed") from exc


def parse_signing_seed(raw: bytes) -> bytes:
    """Accept 32-byte raw seed, 64-byte keypair prefix, or base64/base64url encoded seed."""
    if len(raw) == 32:
        return raw
    text = raw.decode("ascii", errors="strict").strip()
    for decoder in (base64.b64decode, base64.urlsafe_b64decode):
        try:
            padded = text + ("=" * (-len(text) % 4) if decoder is base64.urlsafe_b64decode else "")
            decoded = decoder(padded)
        except (binascii.Error, ValueError):
            continue
        if len(decoded) == 32:
            return decoded
        if len(decoded) == 64:
            return decoded[:32]
    raise VaultCryptoError("signing key must be a 32-byte raw or base64 Ed25519 seed")


def load_signing_key(settings: Settings) -> SigningKey:
    """Load the server's Ed25519 signing key for receipts.

    Prod requires `SERVER_SIGNING_KEY_PATH`; dev/test fall back to a deterministic dev-only seed
    when unset.
    """
    path_str = settings.server_signing_key_path.strip()
    if not path_str:
        if settings.app_env == "prod":
            raise VaultCryptoError("SERVER_SIGNING_KEY_PATH is required in prod")
        return SigningKey(_DEV_SIGNING_SEED)
    path = Path(path_str)
    if not path.is_file():
        raise VaultCryptoError("SERVER_SIGNING_KEY_PATH does not exist")
    try:
        seed = parse_signing_seed(path.read_bytes())
    except UnicodeDecodeError as exc:
        raise VaultCryptoError("invalid signing key file") from exc
    return SigningKey(seed)


def key_id_for(verify_key_bytes: bytes) -> str:
    """First 16 lowercase hex chars of SHA-256(Ed25519 verify key), matching Stage-1 manifests."""
    return hashlib.sha256(verify_key_bytes).hexdigest()[:16]


def sign_bytes(key: SigningKey, payload: bytes) -> bytes:
    """Return a 64-byte detached Ed25519 signature over `payload`."""
    return bytes(key.sign(payload).signature)


def verify_signature(verify_key_bytes: bytes, payload: bytes, signature: bytes) -> bool:
    """Verify a detached Ed25519 signature; returns False on any mismatch or malformed key/sig."""
    if len(verify_key_bytes) != 32 or len(signature) != 64:
        return False
    try:
        VerifyKey(verify_key_bytes).verify(payload, signature)
        return True
    except (BadSignatureError, CryptoError, ValueError):
        return False

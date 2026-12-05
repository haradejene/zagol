"""Python test helper playing the browser client role (CRYPTO_CONTRACT.md & ARCH section 5).

Generates X25519 keybags (primary + filler/decoy wrapped via Argon2id SecretBox),
seals item keys with libsodium SealedBox, encrypts evidence envelopes with XChaCha20-Poly1305
using AAD `(item_id, case_id, user_id)`, computes salted SHA-256 item hashes, and verifies
server hash chains and Ed25519 receipts.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from nacl import pwhash, secret
from nacl.encoding import RawEncoder

from app.core.ids import new_id
from app.vault.chain import ChainEntry, ChainVerifyResult, format_utc_ms, verify_chain
from app.vault.crypto import (
    AEAD_NONCE_BYTES,
    VaultCryptoError,
    aead_decrypt,
    aead_encrypt,
    build_item_aad,
    constant_time_equal,
    generate_item_key,
    generate_x25519_keypair,
    seal_to_public_key,
    unseal_with_keypair,
)
from app.vault.receipts import ReceiptPayload, verify_receipt


def b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def b64u_dec(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def canonical_envelope_bytes(
    *,
    content: bytes | str,
    sender: str | None,
    captured_at: datetime,
    mime: str,
) -> bytes:
    """Serialize the plaintext envelope deterministically before salting + hashing."""
    content_b64 = b64u(content.encode("utf-8") if isinstance(content, str) else content)
    envelope = {
        "v": 1,
        "mime": mime,
        "captured_at": format_utc_ms(captured_at),
        "sender": sender,
        "content_b64": content_b64,
    }
    return json.dumps(envelope, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode(
        "utf-8"
    )


def compute_salted_item_hash(salt: bytes, canonical_envelope: bytes) -> str:
    """Salted `item_hash = SHA-256(salt(16B) || canonical_envelope)` (plan 000 G4)."""
    if len(salt) != 16:
        raise ValueError("salt must be 16 bytes")
    return hashlib.sha256(salt + canonical_envelope).hexdigest()


@dataclass(frozen=True, slots=True)
class EncryptedItemUpload:
    item_id: uuid.UUID
    ciphertext: bytes
    wrapped_item_key: bytes
    sender_ct: bytes | None
    sender_tag: bytes | None
    item_hash: str
    captured_at: datetime
    mime: str
    category: str
    severity: str
    reason_codes: list[str]
    source: str

    def metadata_json(self, *, expected_seq: int | None = None) -> str:
        payload: dict[str, Any] = {
            "item_id": str(self.item_id),
            "source": self.source,
            "wrapped_item_key": b64u(self.wrapped_item_key),
            "sender_ct": b64u(self.sender_ct) if self.sender_ct is not None else None,
            "sender_tag": b64u(self.sender_tag) if self.sender_tag is not None else None,
            "captured_at": format_utc_ms(self.captured_at),
            "category": self.category,
            "severity": self.severity,
            "reason_codes": self.reason_codes,
            "item_hash": self.item_hash,
            "mime": self.mime,
        }
        if expected_seq is not None:
            payload["expected_seq"] = expected_seq
        return json.dumps(payload)


class VaultClient:
    """In-memory simulation of the Zagol PWA zero-knowledge crypto client."""

    def __init__(
        self,
        *,
        user_id: uuid.UUID,
        public_key: bytes | None = None,
        private_key: bytes | None = None,
        sender_hmac_key: bytes | None = None,
    ) -> None:
        self.user_id = user_id
        if public_key is None or private_key is None:
            pk, sk = generate_x25519_keypair()
            self.public_key = pk
            self.private_key = sk
        else:
            self.public_key = public_key
            self.private_key = private_key
        self.sender_hmac_key = sender_hmac_key or os.urandom(32)

    @classmethod
    def create_with_keybag(
        cls,
        *,
        user_id: uuid.UUID,
        pin: str = "246810",
        duress_pin: str | None = None,
    ) -> tuple[VaultClient, dict[str, Any]]:
        """Generate a keypair and build a `PUT /api/v1/me/keybag` payload with Argon2."""
        client = cls(user_id=user_id)
        primary = cls._wrap_slot(client.public_key, client.private_key, pin.encode("utf-8"))
        alt_pk, alt_sk = generate_x25519_keypair()
        alt_secret = duress_pin.encode("utf-8") if duress_pin is not None else os.urandom(32)
        alternate = cls._wrap_slot(alt_pk, alt_sk, alt_secret)
        payload = {
            "primary": primary,
            "alternate": alternate,
            "expected_version": 0,
        }
        return client, payload

    @staticmethod
    def _wrap_slot(public_key: bytes, private_key: bytes, secret_bytes: bytes) -> dict[str, Any]:
        # Test helper uses minimum Argon2 parameters so keybag tests run quickly in CI.
        opslimit = 1
        memlimit = 8192
        salt = os.urandom(16)
        kek = pwhash.argon2id.kdf(
            32,
            secret_bytes,
            salt,
            opslimit=opslimit,
            memlimit=memlimit,
            encoder=RawEncoder,
        )
        nonce = os.urandom(AEAD_NONCE_BYTES)
        wrapped = bytes(secret.SecretBox(kek).encrypt(private_key, nonce))
        return {
            "public_key": b64u(public_key),
            "wrapped_private_key": b64u(wrapped),
            "kdf_params": {
                "alg": "argon2id13",
                "opslimit": opslimit,
                "memlimit": memlimit,
                "salt": b64u(salt),
            },
        }

    @classmethod
    def unlock_from_keybag(
        cls, user_id: uuid.UUID, keybag: dict[str, Any], pin: str
    ) -> VaultClient:
        """Unwrap private key from `GET /api/v1/me/keybag` JSON using PIN."""
        slot = keybag["primary"]
        kdf = slot["kdf_params"]
        kek = pwhash.argon2id.kdf(
            32,
            pin.encode("utf-8"),
            b64u_dec(kdf["salt"]),
            opslimit=kdf["opslimit"],
            memlimit=kdf["memlimit"],
            encoder=RawEncoder,
        )
        wrapped = b64u_dec(slot["wrapped_private_key"])
        private_key = bytes(secret.SecretBox(kek).decrypt(wrapped))
        return cls(
            user_id=user_id,
            public_key=b64u_dec(slot["public_key"]),
            private_key=private_key,
        )

    def encrypt_title(self, title: str, *, context: bytes = b"case-title") -> bytes:
        """Seal-encrypt short metadata (like case title) for the user's own public key."""
        item_key = generate_item_key()
        wrapped = seal_to_public_key(item_key, self.public_key)
        ct = aead_encrypt(title.encode("utf-8"), aad=self.user_id.bytes + context, key=item_key)
        return len(wrapped).to_bytes(2, "big") + wrapped + ct

    def decrypt_title(self, title_ct: bytes, *, context: bytes = b"case-title") -> str:
        wlen = int.from_bytes(title_ct[:2], "big")
        wrapped = title_ct[2 : 2 + wlen]
        ct = title_ct[2 + wlen :]
        item_key = unseal_with_keypair(
            wrapped, public_key=self.public_key, private_key=self.private_key
        )
        return aead_decrypt(ct, aad=self.user_id.bytes + context, key=item_key).decode("utf-8")

    def seal_item(
        self,
        *,
        case_id: uuid.UUID,
        plaintext: bytes | str,
        captured_at: datetime,
        mime: str = "text/plain",
        sender: str | None = None,
        category: str = "threat",
        severity: str = "high",
        reason_codes: list[str] | None = None,
        source: str = "app",
        item_id: uuid.UUID | None = None,
    ) -> EncryptedItemUpload:
        iid = item_id or new_id()
        envelope = canonical_envelope_bytes(
            content=plaintext,
            sender=sender,
            captured_at=captured_at,
            mime=mime,
        )
        salt = os.urandom(16)
        item_hash = compute_salted_item_hash(salt, envelope)
        salted_payload = salt + envelope

        item_key = generate_item_key()
        aad = build_item_aad(iid, case_id, self.user_id)
        ciphertext = aead_encrypt(salted_payload, aad=aad, key=item_key)
        wrapped_item_key = seal_to_public_key(item_key, self.public_key)

        sender_ct: bytes | None = None
        sender_tag: bytes | None = None
        if sender is not None:
            sender_ct = aead_encrypt(sender.encode("utf-8"), aad=aad + b":sender", key=item_key)
            sender_tag = hmac.new(
                self.sender_hmac_key, sender.encode("utf-8"), hashlib.sha256
            ).digest()

        return EncryptedItemUpload(
            item_id=iid,
            ciphertext=ciphertext,
            wrapped_item_key=wrapped_item_key,
            sender_ct=sender_ct,
            sender_tag=sender_tag,
            item_hash=item_hash,
            captured_at=captured_at,
            mime=mime,
            category=category,
            severity=severity,
            reason_codes=reason_codes or [],
            source=source,
        )

    def unseal_item(
        self,
        *,
        case_id: uuid.UUID,
        item_id: uuid.UUID,
        wrapped_item_key: bytes,
        ciphertext: bytes,
        expected_item_hash: str | None = None,
        sender_ct: bytes | None = None,
    ) -> tuple[dict[str, Any], bytes, str | None]:
        """Unseal `wrapped_item_key`, decrypt blob, verify salted `item_hash`, return envelope."""
        item_key = unseal_with_keypair(
            wrapped_item_key,
            public_key=self.public_key,
            private_key=self.private_key,
        )
        aad = build_item_aad(item_id, case_id, self.user_id)
        salted_payload = aead_decrypt(ciphertext, aad=aad, key=item_key)
        if len(salted_payload) < 17:
            raise VaultCryptoError("decrypted payload too short")
        salt = salted_payload[:16]
        envelope_bytes = salted_payload[16:]
        computed_hash = compute_salted_item_hash(salt, envelope_bytes)
        if expected_item_hash is not None and not constant_time_equal(
            computed_hash, expected_item_hash
        ):
            raise VaultCryptoError("item_hash mismatch after decryption")
        envelope: dict[str, Any] = json.loads(envelope_bytes.decode("utf-8"))
        raw_content = b64u_dec(envelope["content_b64"])
        sender_plain: str | None = None
        if sender_ct is not None:
            sender_plain = aead_decrypt(sender_ct, aad=aad + b":sender", key=item_key).decode(
                "utf-8"
            )
        return envelope, raw_content, sender_plain

    @staticmethod
    def verify_chain_response(chain_json: dict[str, Any]) -> tuple[ChainVerifyResult, bool]:
        """Independently verify hash chain links AND every Ed25519 server receipt."""
        entries = [
            ChainEntry(
                seq=it["seq"],
                item_id=uuid.UUID(it["item_id"]),
                item_hash=it["item_hash"],
                prev_chain_hash=it["prev_chain_hash"],
                chain_hash=it["chain_hash"],
                captured_at=datetime.fromisoformat(it["captured_at"]),
            )
            for it in chain_json["items"]
        ]
        chain_res = verify_chain(chain_json["genesis_hash"], entries)
        vk_bytes = b64u_dec(chain_json["server_verify_key"])
        receipts_ok = all(
            verify_receipt(
                vk_bytes,
                ReceiptPayload(
                    case_id=uuid.UUID(r["case_id"]),
                    seq=r["seq"],
                    chain_hash=r["chain_hash"],
                    received_at=datetime.fromisoformat(r["received_at"]),
                    signature=b64u_dec(r["signature"]),
                    key_id=r["key_id"],
                ),
            )
            for r in chain_json["receipts"]
        )
        return chain_res, receipts_ok

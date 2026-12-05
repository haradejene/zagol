"""S5 unit and Hypothesis property tests for vault crypto, hash chain, and Ed25519 receipts."""

from __future__ import annotations

import os
import tempfile
import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from nacl.signing import SigningKey

from app.core.settings import Settings
from app.vault.chain import ChainEntry, compute_chain_hash, genesis_hash, verify_chain
from app.vault.crypto import (
    VaultCryptoError,
    aead_decrypt,
    aead_encrypt,
    build_item_aad,
    constant_time_equal,
    generate_x25519_keypair,
    key_id_for,
    load_signing_key,
    seal_to_public_key,
    unseal_with_keypair,
    zeroize,
)
from app.vault.receipts import issue_receipt, verify_receipt
from tests.helpers.vault_client import VaultClient


def test_vault_client_roundtrip_and_aad_binding() -> None:
    uid = uuid.uuid4()
    cid = uuid.uuid4()
    client, keybag = VaultClient.create_with_keybag(user_id=uid, pin="123456")
    unlocked = VaultClient.unlock_from_keybag(uid, keybag, "123456")
    assert unlocked.public_key == client.public_key
    assert unlocked.private_key == client.private_key

    # Title round-trip
    title_ct = client.encrypt_title("Case Alpha - Harassment")
    assert b"Case Alpha" not in title_ct
    assert unlocked.decrypt_title(title_ct) == "Case Alpha - Harassment"

    # Item seal -> unseal round-trip
    captured = datetime(2026, 12, 4, 11, 22, 33, 456000, tzinfo=UTC)
    secret_msg = "Threatening synthetic message with Amharic: ሰላም"
    up = client.seal_item(
        case_id=cid,
        plaintext=secret_msg,
        captured_at=captured,
        sender="@synthetic_actor",
        reason_codes=["VIOLENCE_THREAT"],
    )
    assert secret_msg.encode("utf-8") not in up.ciphertext
    assert b"@synthetic_actor" not in up.ciphertext
    assert up.sender_ct is not None
    assert b"@synthetic_actor" not in up.sender_ct

    env, raw, sender_plain = unlocked.unseal_item(
        case_id=cid,
        item_id=up.item_id,
        wrapped_item_key=up.wrapped_item_key,
        ciphertext=up.ciphertext,
        expected_item_hash=up.item_hash,
        sender_ct=up.sender_ct,
    )
    assert raw.decode("utf-8") == secret_msg
    assert sender_plain == "@synthetic_actor"
    assert env["mime"] == "text/plain"

    # Cross-case, cross-user, cross-item AAD tampering must fail decryption
    with pytest.raises(VaultCryptoError):
        unlocked.unseal_item(
            case_id=uuid.uuid4(),
            item_id=up.item_id,
            wrapped_item_key=up.wrapped_item_key,
            ciphertext=up.ciphertext,
        )
    with pytest.raises(VaultCryptoError):
        unlocked.unseal_item(
            case_id=cid,
            item_id=uuid.uuid4(),
            wrapped_item_key=up.wrapped_item_key,
            ciphertext=up.ciphertext,
        )
    other_client = VaultClient(user_id=uuid.uuid4())
    with pytest.raises(VaultCryptoError):
        other_client.unseal_item(
            case_id=cid,
            item_id=up.item_id,
            wrapped_item_key=up.wrapped_item_key,
            ciphertext=up.ciphertext,
        )


def test_crypto_helpers_sealed_box_signing_and_zeroize() -> None:
    pk, sk = generate_x25519_keypair()
    other_pk, other_sk = generate_x25519_keypair()
    sealed = seal_to_public_key(b"32-byte-secret-material-example!", pk)
    assert unseal_with_keypair(sealed, public_key=pk, private_key=sk) == (
        b"32-byte-secret-material-example!"
    )
    with pytest.raises(VaultCryptoError):
        unseal_with_keypair(sealed, public_key=other_pk, private_key=other_sk)
    with pytest.raises(VaultCryptoError):
        unseal_with_keypair(sealed, public_key=other_pk, private_key=sk)

    aad = build_item_aad(uuid.uuid4(), uuid.uuid4(), uuid.uuid4())
    key = os.urandom(32)
    ct = aead_encrypt(b"hello", aad=aad, key=key)
    assert aead_decrypt(ct, aad=aad, key=key) == b"hello"
    with pytest.raises(VaultCryptoError):
        aead_decrypt(ct, aad=aad + b"x", key=key)

    assert constant_time_equal("abc", "abc") is True
    assert constant_time_equal("abc", "abd") is False

    buf = bytearray(b"secret-key-bytes")
    zeroize(buf)
    assert buf == bytearray(len(buf))

    with tempfile.NamedTemporaryFile(delete=False) as tf:
        tf.write(os.urandom(32))
        key_path = Path(tf.name)
    try:
        loaded = load_signing_key(Settings(app_env="test", server_signing_key_path=str(key_path)))
        assert len(bytes(loaded.verify_key)) == 32
    finally:
        key_path.unlink(missing_ok=True)


def test_receipts_sign_and_detect_tampering() -> None:
    key = SigningKey.generate()
    vk = bytes(key.verify_key)
    cid = uuid.uuid4()
    ch = compute_chain_hash(genesis_hash(cid), "a" * 64, datetime(2026, 12, 4, 12, 0, tzinfo=UTC))
    rec = issue_receipt(
        key,
        case_id=cid,
        seq=1,
        chain_hash=ch,
        received_at=datetime(2026, 12, 4, 12, 0, 1, 500000, tzinfo=UTC),
    )
    assert rec.key_id == key_id_for(vk)
    assert verify_receipt(vk, rec) is True

    # Tamper each signed field -> verification must fail
    assert verify_receipt(vk, replace(rec, case_id=uuid.uuid4())) is False
    assert verify_receipt(vk, replace(rec, seq=2)) is False
    assert verify_receipt(vk, replace(rec, chain_hash="b" * 64)) is False
    assert (
        verify_receipt(
            vk,
            replace(rec, received_at=datetime(2026, 12, 4, 12, 0, 2, tzinfo=UTC)),
        )
        is False
    )
    assert verify_receipt(vk, replace(rec, signature=b"\x00" * 64)) is False
    assert verify_receipt(bytes(SigningKey.generate().verify_key), rec) is False


_HASH_CHARS = "0123456789abcdef"


def _build_entries(
    case_id: uuid.UUID,
    item_specs: list[tuple[str, int]],
) -> tuple[str, list[ChainEntry]]:
    genesis = genesis_hash(case_id)
    prev = genesis
    base = datetime(2026, 12, 4, 10, 0, 0, tzinfo=UTC)
    entries: list[ChainEntry] = []
    for seq, (item_hash, offset_ms) in enumerate(item_specs, start=1):
        captured = base + timedelta(milliseconds=offset_ms)
        ch = compute_chain_hash(prev, item_hash, captured)
        entries.append(
            ChainEntry(
                seq=seq,
                item_id=uuid.uuid4(),
                item_hash=item_hash,
                prev_chain_hash=prev,
                chain_hash=ch,
                captured_at=captured,
            )
        )
        prev = ch
    return genesis, entries


@given(
    specs=st.lists(
        st.tuples(
            st.text(alphabet=_HASH_CHARS, min_size=64, max_size=64),
            st.integers(min_value=0, max_value=10_000_000),
        ),
        min_size=1,
        max_size=15,
    ),
    data=st.data(),
)
@settings(max_examples=60)
def test_hypothesis_chain_alter_remove_insert_and_reorder_fail_at_exact_seq(
    specs: list[tuple[str, int]],
    data: st.DataObject,
) -> None:
    cid = uuid.uuid4()
    genesis, entries = _build_entries(cid, specs)
    assert verify_chain(genesis, entries).valid is True

    idx = data.draw(st.integers(min_value=0, max_value=len(entries) - 1))
    target = entries[idx]

    # 1) Alter item_hash -> breaks at target.seq
    alt_hash = ("0" if target.item_hash[0] != "0" else "1") + target.item_hash[1:]
    altered = list(entries)
    altered[idx] = ChainEntry(
        seq=target.seq,
        item_id=target.item_id,
        item_hash=alt_hash,
        prev_chain_hash=target.prev_chain_hash,
        chain_hash=target.chain_hash,
        captured_at=target.captured_at,
    )
    res_alt = verify_chain(genesis, altered)
    assert res_alt.valid is False
    assert res_alt.broken_seq == idx + 1

    # 2) Alter captured_at -> breaks at target.seq
    altered_ts = list(entries)
    altered_ts[idx] = ChainEntry(
        seq=target.seq,
        item_id=target.item_id,
        item_hash=target.item_hash,
        prev_chain_hash=target.prev_chain_hash,
        chain_hash=target.chain_hash,
        captured_at=target.captured_at + timedelta(milliseconds=1),
    )
    res_ts = verify_chain(genesis, altered_ts)
    assert res_ts.valid is False
    assert res_ts.broken_seq == idx + 1

    # 3) Remove any item -> breaks at idx + 1 (seq gap or expected head mismatch)
    removed = entries[:idx] + entries[idx + 1 :]
    res_rm = verify_chain(
        genesis,
        removed,
        expected_last_hash=entries[-1].chain_hash,
        expected_count=len(entries),
    )
    assert res_rm.valid is False
    assert res_rm.broken_seq == idx + 1

    # 4) Insert an extra item -> breaks at idx + 1 (or seq gap at insertion point)
    extra = ChainEntry(
        seq=idx + 1,
        item_id=uuid.uuid4(),
        item_hash="f" * 64,
        prev_chain_hash=target.prev_chain_hash,
        chain_hash="e" * 64,
        captured_at=target.captured_at,
    )
    inserted = [*entries[:idx], extra, *entries[idx:]]
    res_ins = verify_chain(genesis, inserted)
    assert res_ins.valid is False
    assert res_ins.broken_seq == idx + 1

    # 5) Reorder (swap two distinct entries) -> breaks at earliest swapped seq (idx + 1)
    if len(entries) >= 2:
        i = data.draw(st.integers(min_value=0, max_value=len(entries) - 2))
        j = data.draw(st.integers(min_value=i + 1, max_value=len(entries) - 1))
        swapped = list(entries)
        swapped[i], swapped[j] = swapped[j], swapped[i]
        res_swap = verify_chain(genesis, swapped)
        assert res_swap.valid is False
        assert res_swap.broken_seq == i + 1

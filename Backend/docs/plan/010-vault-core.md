# 010: Vault Core — Cases, Sealed Items, Hash Chain & Receipts (Slice S5)

**Spec references:** `docs/ARCHITECTURE.md` (§4, §5, §6), `docs/SRS.md` (§4.7 `FR-EVD-1..12`), `docs/CRYPTO_CONTRACT.md` (§5), `docs/PROGRESS.md` (S5 overrides), `docs/plan/000-backend-plan.md` (decisions 5, 6, C3, C4, G3, G4, G5), `docs/BUILD_PROMPTS.md` (Prompt 10), `CLAUDE.md` (rules 2, 3).

---

## 1. Context & Settled Overrides

Per `docs/PROGRESS.md` ("Changes to apply when running each BUILD_PROMPT") and `docs/plan/000-backend-plan.md`:
1. **Server is the sequencer (G3 / Decision 5):** The client encrypts an evidence envelope locally using a client-generated UUIDv7 `item_id`, binds `aad = item_id || case_id || user_id` (not `seq`, so offline queues do not force re-encryption), and uploads ciphertext + metadata. The server locks the case row, assigns monotonic `seq` (`1, 2, 3, ...`), computes `chain_hash`, stores metadata + S3 ciphertext blob, and signs an Ed25519 receipt.
2. **Salted item hash (G4 / Decision 6):** `item_hash = SHA-256(salt(16B) || canonical_envelope).hexdigest()`. The 16-byte random salt stays inside the client-encrypted envelope (`ciphertext`), defeating confirmation guesses against the DB.
3. **Envelope metadata on `evidence_items` (G5):** Include `sender_tag` (`bytea`, 32-byte client-computed HMAC of sender) and `reason_codes` (`ARRAY(String)`, enum codes only — never content) alongside `sender_ct` (`LargeBinary`), `category`, `severity`, `mime`, `size_bytes`.
4. **S3 key layout (`app/core/storage.py`):** Store ciphertext blobs at `u/{user_id}/cases/{case_id}/{item_id}.bin` inside `settings.s3_bucket`, so `DELETE /me` (`delete_prefix(..., user_prefix(user_id))`) and case/item deletion remove blobs cleanly.
5. **FR-REG-4:** Vault routes sit under `/api/v1/cases` and `/api/v1/items` (`TIER1_PREFIXES`), guarded by `require_user` (Tier 1+), never `require_verified`.

---

## 2. Architecture & Files

### A. Cryptographic Primitives (`app/vault/crypto.py`)
Pure PyNaCl / hashlib helpers (zero custom crypto, OS CSPRNG):
- **XChaCha20-Poly1305 AEAD (`nacl.bindings.crypto_aead_xchacha20poly1305_ietf_*`):**
  - `build_item_aad(item_id: UUID, case_id: UUID, user_id: UUID) -> bytes`: canonical 48-byte big-endian binary `item_id.bytes + case_id.bytes + user_id.bytes`.
  - `aead_encrypt` / `aead_decrypt`: `nonce(24B) || ciphertext_with_tag` wire format matching `CRYPTO_CONTRACT.md` §5.
- **Sealed Boxes (`nacl.public.SealedBox`):**
  - `seal_to_public_key(plaintext: bytes, public_key: bytes) -> bytes`
  - `unseal_with_keypair(sealed: bytes, public_key: bytes, private_key: bytes) -> bytes`
- **Ed25519 Signing (`nacl.signing.SigningKey`, `VerifyKey`):**
  - `load_signing_key(settings: Settings) -> SigningKey`: reads 32-byte seed (raw or base64) from `settings.server_signing_key_path`; fails fast if missing in `prod`, falls back to deterministic dev-only seed in `dev`/`test`.
  - `key_id_for(verify_key_bytes: bytes) -> str`: `sha256(verify_key_bytes).hexdigest()[:16]` (matches `app/ai/stage1.py`).
  - `sign_bytes` / `verify_signature` (raises typed `VaultCryptoError` on tampered signature).
- **Constant-time compare:** `constant_time_equal(a: bytes | str, b: bytes | str) -> bool` via `hmac.compare_digest`.

### B. Hash Chain (`app/vault/chain.py`)
- **Canonical formatting:**
  - `genesis_hash(case_id: UUID) -> str`: domain-separated SHA-256 hex digest `SHA-256(b"zagol-chain-genesis-v1:" + case_id.bytes).hexdigest()` (64 lowercase hex chars, deterministic per case and persisted on `cases.genesis_hash`).
  - `format_utc_ms(dt: datetime) -> str`: strict RFC 3339 UTC with milliseconds (`YYYY-MM-DDTHH:MM:SS.mmmZ`, ensuring database round-trip precision consistency with PostgreSQL microsecond/millisecond storage).
  - `compute_chain_hash(prev_chain_hash: str, item_hash: str, captured_at: datetime) -> str`: `SHA-256(f"{prev_chain_hash}|{item_hash}|{format_utc_ms(captured_at)}".encode("ascii")).hexdigest()`.
- **Verification:**
  - `ChainVerifyResult(valid: bool, broken_seq: int | None, reason: str | None)`
  - `verify_chain(genesis: str, entries: Sequence[ChainEntry]) -> ChainVerifyResult`: verifies contiguous `seq == 1..N`, `prev_chain_hash` links, and recomputed `chain_hash`, returning the exact `broken_seq` when any item is altered, reordered, inserted, or deleted.

### C. Server Receipts (`app/vault/receipts.py`)
- Canonical payload: `b"zagol-receipt-v1:" + case_id.bytes + seq.to_bytes(8, "big") + bytes.fromhex(chain_hash) + format_utc_ms(received_at).encode("ascii")`.
- `issue_receipt(...) -> ReceiptData`: signs canonical payload with server Ed25519 `SigningKey`, attaches `key_id` and `received_at`.
- `verify_receipt(...) -> bool`: checks Ed25519 signature against `VerifyKey` (constant-time signature verification via libsodium).

### D. Database Models & Migration (`0003`)
- `app/db/models/vault.py`:
  - `Case`: `id`, `user_id` (FK `users.id` CASCADE), `title_ct` (`LargeBinary`), `status` (`open|archived|shared`), `share_mode` (`none|anonymous|identified`), `insight_opt_in` (`bool`), `genesis_hash` (`String(64)`), `next_seq` (`int`, server_default `1` — monotonic counter so deleting a tail item never reuses an old `seq`!), `created_at`, `updated_at`.
  - `EvidenceItem`: `id`, `case_id` (FK `cases.id` CASCADE), `user_id` (FK `users.id` CASCADE), `seq`, `source` (`app|telegram|share`), `ciphertext_ref` (`String(255)`), `wrapped_item_key` (`LargeBinary`), `sender_ct` (`LargeBinary | None`), `sender_tag` (`LargeBinary | None`), `captured_at`, `category`, `severity`, `reason_codes` (`ARRAY(String(48))`), `item_hash` (`String(64)`), `chain_hash` (`String(64)`), `prev_chain_hash` (`String(64)`), `size_bytes` (`int`), `mime` (`String(128)`), `created_at`. Unique `(case_id, seq)`.
  - `ChainReceipt`: `id`, `case_id` (FK `cases.id` CASCADE), `user_id` (FK `users.id` CASCADE), `seq`, `chain_hash` (`String(64)`), `received_at`, `signature` (`LargeBinary`), `key_id` (`String(32)`). Unique `(case_id, seq)`.
- Migration `Backend/app/db/migrations/versions/20261204_0003_vault_core.py`: creates tables, check constraints (`NAMING_CONVENTION`), indexes, and grants `SELECT, INSERT, UPDATE, DELETE` to `zagol_app`.
- Update `Backend/tests/integration/db/test_migrations.py` (`CORE`) and `test_roles_and_cascade.py` (populate `cases`, `evidence_items`, `chain_receipts` in cascade test).

### E. API Routes (`app/vault/router.py`, `app/vault/service.py`, `app/vault/schemas.py`)
Mounted under `/api/v1` (all `require_user`, Tier 1+):
- `GET /api/v1/cases`, `POST /api/v1/cases` (accepts client-encrypted `title_ct`, optional `Idempotency-Key` / defaults)
- `GET /api/v1/cases/{case_id}`, `PATCH /api/v1/cases/{case_id}`, `DELETE /api/v1/cases/{case_id}` (deletes case DB row + all S3 ciphertext blobs under `u/{user_id}/cases/{case_id}/`)
- `POST /api/v1/cases/{case_id}/items` (client uploads ciphertext + metadata; optional `expected_seq` -> `409 seq_conflict`; validates `item_hash` hex format, `wrapped_item_key` size, `size_bytes`, upload size limit; uploads ciphertext to S3 first, rolls back S3 object if DB fails; writes `EvidenceItem` + signed `ChainReceipt`; returns item + receipt)
- `GET /api/v1/cases/{case_id}/items` (filterable by `severity`, `category`, `source`; metadata + `wrapped_item_key` + chain hashes, never plaintext)
- `GET /api/v1/cases/{case_id}/chain` (returns `genesis_hash`, ordered chain items `{seq, item_id, item_hash, prev_chain_hash, chain_hash, captured_at}`, receipts `{seq, chain_hash, received_at, signature, key_id}`, plus `server_verify_key` / `key_id` and `chain_valid` check)
- `GET /api/v1/items/{item_id}/blob` (streams raw ciphertext bytes only, `application/octet-stream`, `Cache-Control: no-store`)
- `DELETE /api/v1/items/{item_id}` (removes item DB row + S3 ciphertext blob; receipt/audit behavior noted below)

### F. Browser-Role Client Helper (`tests/helpers/vault_client.py`) & Tests
- Python helper simulating the PWA client (`generate_keybag`, `wrap_keypair`, `unwrap_keypair`, `encrypt_item`, `decrypt_item`, `compute_item_hash`, `verify_case_chain`).
- Unit & Hypothesis property tests (`tests/unit/vault/`):
  - Sealed-box + XChaCha20-Poly1305 + AAD binding round-trip & cross-case/cross-user/cross-item AAD rejection.
  - Ed25519 receipt signing & tampering rejection.
  - Hypothesis tests proving altering, reordering, inserting, or deleting any item breaks chain verification at the exact offending `seq`.
- Integration & Privacy tests (`tests/integration/vault/` + `tests/privacy/flows.py`):
  - Full API round-trip with real PostgreSQL + MinIO (when available / CI), concurrent append `409` test, case delete removing S3 ciphertext blobs, `DELETE /me` erasing everything, and canary test proving DB (`pg_dump`), MinIO objects, and logs contain zero plaintext.

---

## 3. Open Questions / Design Choices for Confirmation

1. **Item upload format (`POST /api/v1/cases/{id}/items`):** Upload `multipart/form-data` (`ciphertext` binary file part + `metadata` JSON string or form fields, with a higher `BodySizeLimitMiddleware` path limit e.g. `16 MiB`), or JSON with base64url-encoded `ciphertext`?
2. **Deleting an individual item vs hash-chain receipts (`DELETE /items/{id}`):** When a survivor deletes a single item (`FR-EVD-12`), should `DELETE /items/{id}` delete only the `evidence_items` row + ciphertext blob (preserving or also removing its `chain_receipts` row, noting `chain_hash` of later items in the case remains cryptographically tied unless it's a case-level delete)? Or should `evidence_items` + `chain_receipts` both cascade/delete with the item?
3. **Concurrent appends (`409` vs server serialization):** In `docs/plan/000-backend-plan.md` §6 (`S5`), there is a test requirement `"concurrent appends -> one wins, the other gets 409"`. Should `POST /cases/{id}/items` take an optional `expected_seq` (or `prev_chain_hash`) field that returns `409 seq_conflict` on stale clients while still protecting `seq` with `SELECT ... FOR UPDATE` on `cases`?

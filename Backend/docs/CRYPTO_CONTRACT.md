# CRYPTO_CONTRACT: client ↔ server crypto and auth contract

Status: **draft v0.1 (S4), pending agreement with the frontend owner** (plan 000 decision 12).
Library on the client: **libsodium.js** (`libsodium-wrappers-sumo`, for `crypto_pwhash`).
Encoding on the wire: **base64url without padding** for every binary field.

Sections 1-4 are implemented (S4). Section 5 is a preview that S5 will finalize.

## 1. Sessions (implemented)

- Sign-in endpoints set three cookies:
  - `zagol_session`: access token, httpOnly, about 15 minutes.
  - `zagol_refresh`: refresh token, httpOnly, path `/api/v1/auth`, 30 days. Sessions also end after 7 days without a refresh.
  - `zagol_csrf`: readable by JS.
- Send `credentials: "include"` on every request.
- On every POST, PUT, PATCH and DELETE, copy the `zagol_csrf` cookie into the `X-CSRF-Token` header.
- When an API call returns 401, call `POST /api/v1/auth/refresh` (with the CSRF header) once, then retry. If refresh returns 401 too, the session is over: show the sign-in screen.
- Never refresh in parallel from two tabs. Using a rotated-out refresh token is treated as theft and **revokes the session** (`refresh_reused`).
- `POST /auth/panic` signs out every device and deletes nothing. The client then wipes its local data (FR-SAF-5).

## 2. Code-only accounts (implemented)

- The server never sees her PIN or phrase. The client derives a 32-byte secret and sends it as `secret`:
  `secret = crypto_pwhash(32, utf8(phrase), salt = BLAKE2b-128("zagol-code-v1" ‖ account_code), OPSLIMIT_MODERATE, MEMLIMIT_MODERATE, ALG_ARGON2ID13)`.
- `POST /auth/code/register {secret}` returns an `account_code` like `XXXX-XXXX-XXXX-XXXX`. It is shown once, and she must write it down.
- **Open question:** registration needs the salt before the code exists. Options:
  - (a) The client generates the account code (preferred; the server then only checks the format).
  - (b) Use a fixed salt for registration.

  Until this is agreed, the server accepts any 32-64 byte secret and does argon2id over it again.
- `POST /auth/code/login {account_code, secret}`. Five failures lock the account code for 15 minutes.

## 3. Key bag (implemented)

`PUT /api/v1/me/keybag`:
```json
{
  "primary":   {"public_key": "<32B X25519>", "wrapped_private_key": "<40-512B>",
                "kdf_params": {"alg": "argon2id13", "opslimit": 3, "memlimit": 268435456, "salt": "<b64url 16B>"}},
  "alternate": {"...same shape..."},
  "recovery_wrapped_private_key": "<optional>",
  "expected_version": 0
}
```
- Keypair: `crypto_box_keypair()` (X25519).
- Wrapping:
  - `kek = crypto_pwhash(32, PIN, salt, opslimit, memlimit, ALG_ARGON2ID13)`
  - `wrapped_private_key = nonce(24) ‖ crypto_secretbox_easy(private_key, nonce, kek)`
- **`alternate` is always sent.**
  - With a duress PIN, it is the decoy vault's keypair, wrapped with the duress PIN (FR-SAF-4).
  - Without one, it is filler: a fresh keypair wrapped with a random 32-byte key that is then thrown away. The shape and sizes are identical.
- Unlock: try the PIN against `primary`; if that fails, against `alternate`. Whichever opens decides which vault she sees. The server can't tell whether a decoy exists.
- `expected_version` is the current version (0 to create). A mismatch returns 409 `keybag_version_conflict`.
- Recovery: `recovery_wrapped_private_key` wraps the primary private key with a key derived from her recovery phrase. It uses the same format, and its own salt is stored inside the blob as its first 16 bytes.

## 4. Telegram Login (implemented)

Post the widget's callback object unchanged to `POST /api/v1/auth/telegram`. Each payload works once, and only within 5 minutes.

## 5. Evidence items (preview, finalized in S5)

- `item_key = randombytes(32)`.
- `ciphertext = nonce(24) ‖ crypto_aead_xchacha20poly1305_ietf_encrypt(envelope, aad, nonce, item_key)`, with `aad = item_id ‖ case_id ‖ user_id` (plan decision 5).
- `wrapped_item_key = crypto_box_seal(item_key, public_key)`.
- `item_hash = SHA-256(salt ‖ canonical_envelope)`; the salt (16 bytes) lives inside the ciphertext (decision 6).
- The server assigns `seq` and computes `chain_hash` (decision 5).

## 6. Sharing with an organisation (implemented, S13)

- **Recipients**: `GET /api/v1/share/preview` returns each org member's X25519 public key
  (`member_id`, `public_key`, base64url). Members added later get no access to earlier shares.
- **Items**: for each item she shares, her client decrypts it locally, generates a fresh 32-byte
  key, re-encrypts with XChaCha20-Poly1305 and uploads the blob to
  `PUT /api/v1/share/{share_id}/items/{shared_item_id}` (raw body, exact `size_bytes`).
  AAD = `b"zagol-share-aad-v1:" + shared_item_id.bytes` (16-byte UUID). Her account, case and vault
  item ids are NOT in the AAD, so an anonymous share carries no identifier. The item key is sealed
  (libsodium SealedBox) to every recipient; `wrapped_keys` must cover exactly the current
  recipients or the server answers 409 `recipients_changed`.
- **Thread**: per share, her client makes an X25519 key pair; the public key is
  `thread_public_key`, the private key is sealed to HER key-bag public key (`thread_key_wrapped`,
  returned only to her). Each message uses a fresh key, sealed to `"survivor"` (the thread key)
  and to members; the AAD is a client choice and not checked by the server.
- **Notes**: encrypted to org members only; she never receives notes.
- **Withdraw** deletes the blobs, wrapped keys, messages and notes on the server.

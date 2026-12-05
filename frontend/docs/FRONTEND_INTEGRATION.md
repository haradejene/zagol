# Zagol frontend and backend integration guide

> **Scope:** the contract between the Next.js PWA (`frontend/`) and the FastAPI backend (`Backend/`): transport, auth, crypto, endpoint mapping and local setup.
> **Updated:** 2026-12-04, after frontend slices F0 and F1. Slice status lives in `docs/PROGRESS.md`; the slice list in `docs/INTEGRATION_PROMPTS.md`; the full plan in `docs/plan/001-ui-integration-plan.md`.
> **Source of truth order:** backend code and tests > `Backend/docs/openapi.json` > `Backend/docs/ARCHITECTURE.md` / `AI_SPEC.md` / `CRYPTO_CONTRACT.md` > `Backend/docs/SRS.md`.

Sections 2 to 5 below were written during the first wiring pass and are kept as the contract reference. Section 1 and section 6 are current.

---

## 1. Readiness matrix (current)

Backend slices S0 to S14 and S17 are done; S15, S16, S18 to S21 are still to do (`Backend/docs/PROGRESS.md`).

| Area | Frontend today | Backend | Next frontend slice |
|---|---|---|---|
| Typed API client | Generated from OpenAPI (`npm run gen:api`, checked by `npm run check:api`); wire types in `src/types/index.ts` alias the generated schema | `docs/openapi.json` | Regenerate after every backend export |
| Transport, cookies, CSRF | Same-origin proxy (`/api/v1` rewrite to `BACKEND_ORIGIN`), CSRF header, RFC 7807 errors | S2, S4 | Done |
| Auth, PIN lock, duress, panic | Real endpoints on `/register` and `/login`; PIN lock gate on every dashboard screen; decoy vault; panic wipe; disguise calendar | S4 | Done (F2); unlock needs a connection (decision 2026-12-04) |
| Zero-knowledge vault | libsodium key bag, sealed items, AAD, receipts (`src/lib/crypto`) | S5 | Done (F4): filters, blind sender search, encrypted notes, offline queue |
| Service worker | Allowlist cache (`src/lib/pwa/cachePolicy.ts`); `/api/*` and signed-in pages are network-only | n/a | Done (F1) |
| Share target | Service-worker hand-off; the URL carries only a one-time `sid` | n/a (client encrypts, `POST /cases/{id}/items`) | Done (F1) |
| Detector | Calls `/detect`, `/detect/redact-preview`, `/detect/deep`, `/detect/screenshot` | S7, S8, S9, S17 | F3: on-device Stage 1 and parity vectors |
| Packs and verification | Old `export-pdf` call | S6 done: `/cases/{id}/manifest`, `/packs/render`, `/verify` | F5 |
| Photo Shield, Code Red, Stalking | Client dHash works; paths outdated | S11 done | F6, F9 |
| Circle and Danger Protocol | UI only | S12 done | F7 |
| Assistant and Telegram | Assistant UI; Telegram page | S14, S10, K2 done | Done (F8) |
| Advocate sharing and admin portal | Static demo data | S13 done (`GET /me/orgs`: backend gap K1) | F10, F11 |
| Helplines and templates | Offline content pack in `public/content` (`npm run sync:content`); `HelplineStrip` | `Backend/data` (helplines from `advocate/referrals.yaml`) | Replace the sync script with a backend export (K4) |
| Impunity Map, USSD, Tier 2 | Not started | S15, S16, S19 to do | F13 |
| Community | Mocked | Deferred to Release 2 | n/a |

---

## 2. Transport, Cookies, CSRF, and Error Handling

### 2.1 Base URL & Same-Origin Proxy Recommendation
- **Current frontend (done):** `src/lib/api/client.ts` uses `process.env.NEXT_PUBLIC_API_BASE_URL ?? "/api/v1"`, and `next.config.ts` rewrites `/api/v1/*` to `BACKEND_ORIGIN` (default `http://127.0.0.1:8000`; this machine uses 8001 because port 8000 is taken, set in `.env.local`). The notes below explain why.
- **Current backend:** `Backend/.env.example` sets `CORS_ORIGINS=http://localhost:3000`.
- **Critical cookie + Edge middleware issue:**
  1. The backend sets `zagol_session` and `zagol_refresh` as **`httpOnly` cookies** on the API origin (`localhost:8001`).
  2. If the browser visits `http://127.0.0.1:3000` while `CORS_ORIGINS=http://localhost:3000`, CORS fails.
  3. In production (or different ports/subdomains), cross-site cookie rules (`SameSite=Lax` / third-party cookie restrictions) and Next.js Edge `middleware.ts` reading cookies from the **frontend origin** make direct cross-origin API calls fragile.
- **Recommended fix (`frontend/next.config.ts`):**
  Configure a same-origin Next.js rewrite in development/single-origin deployments, or set `NEXT_PUBLIC_API_BASE_URL=/api/v1` and proxy `/api/v1/:path*` → `${BACKEND_INTERNAL_URL}/api/v1/:path*`:
  ```ts
  async rewrites() {
    const backend = process.env.BACKEND_ORIGIN ?? "http://127.0.0.1:8001";
    return [{ source: "/api/v1/:path*", destination: `${backend}/api/v1/:path*` }];
  }
  ```
  Why this helps immediately:
  - Browser cookies (`zagol_session`, `zagol_refresh`, `zagol_csrf`) live on the exact Next.js origin so `middleware.ts` can read `zagol_session` directly without cross-port cookie friction.
  - Zero CORS preflight overhead on every POST/PATCH/DELETE.
  - If deploying frontend and API on separate origins instead, configure `CORS_ORIGINS` with the exact frontend origin and ensure `zagol_session` checks happen via `GET /api/v1/me` client/server fetch rather than expecting cross-origin cookies inside Next.js middleware.

### 2.2 HTTP Client Refactor (`frontend/src/lib/api/client.ts`)
Update `apiRequest` to satisfy `Backend/app/auth/rbac.py`, `Backend/app/auth/sessions.py`, and `Backend/app/core/errors.py`:

1. **CSRF Double-Submit Header (`X-CSRF-Token`)**:
   - On every non-safe method (`POST`, `PUT`, `PATCH`, `DELETE`), read `document.cookie` for `zagol_csrf` and attach header `X-CSRF-Token: <value>`.
   - Note: An initial unauthenticated `POST` (`/auth/otp/request`, `/auth/otp/verify`, `/auth/code/register`, `/auth/code/login`, `/auth/telegram`, `/detect*`) has no session cookie yet and does not need `X-CSRF-Token`. Once `zagol_session` exists, **every** unsafe request (including `POST /auth/refresh`, `POST /cases`, `POST /detect`, etc.) requires `X-CSRF-Token` or returns `403 csrf_failed`.
2. **Multipart (`FormData`) Support**:
   - Remove unconditional `"Content-Type": "application/json"`. Set `"Content-Type": "application/json"` only when `options.body` is a string (`!(options.body instanceof FormData)`). Leaving it unset for `FormData` lets the browser generate the multipart boundary needed by `POST /api/v1/cases/{id}/items` and `POST /api/v1/detect/screenshot`.
3. **401 Token Refresh with Single-Flight Lock**:
   - Per `Backend/docs/CRYPTO_CONTRACT.md` §1: **never refresh in parallel from two tabs/calls**, because reusing a rotated-out refresh token revokes the entire session (`401 refresh_reused`).
   - Implement an in-memory promise singleton `refreshInFlight: Promise<boolean> | null` (plus optional `BroadcastChannel` / `navigator.locks` across tabs) that calls `POST /api/v1/auth/refresh` (with `credentials: "include"` and `X-CSRF-Token`), retries the original request once on success, or redirects to `/login` on `401`.
4. **RFC 7807 `application/problem+json` Parsing**:
   - Backend errors follow:
     ```json
     {
       "type": "urn:zagol:problem:<code>",
       "title": "Human phrase",
       "status": 403,
       "code": "consent_required",
       "detail": "Optional safe explanation",
       "request_id": "uuid",
       "retry_after": 60,
       "purpose": "ocr_fallback",
       "errors": [{ "loc": ["body", "field"], "type": "value_error" }]
     }
     ```
   - Parse `details.code`, `details.retry_after` (or `Retry-After` header), `details.purpose`, and `details.errors` in `ApiError` so UI components localize messages by `code` (consistent with `Backend/CLAUDE.md`).
5. **Language Header**:
   - Attach `Accept-Language: <current locale>` (`en` | `am` | `om`) from `zagol_locale` so backend error/template responses negotiate automatically.
6. **Binary Blob Helper**:
   - Add `apiBlob(path)` returning `ArrayBuffer` / `Uint8Array` for `GET /api/v1/items/{item_id}/blob` (`application/octet-stream`), instead of calling `response.json()`.

---

## 3. Authentication, Registration, Middleware & Roles Alignment

### 3.1 Middleware & Session Cookie Mismatches (`frontend/src/middleware.ts`, `lib/auth/session.ts`)
- **Current frontend (`lib/auth/session.ts`) expects:**
  - `zagol_session`
  - `zagol_role` (`"user" | "advocate" | "super_admin"`)
  - `zagol_verified === "true"`
- **Backend reality:**
  - Backend **only** sets `zagol_session` (`httpOnly`), `zagol_refresh` (`httpOnly`), and `zagol_csrf` (JS-readable). It **never** sets `zagol_role` or `zagol_verified`.
  - Backend enforces **FR-REG-4**: every Tier 1 signed-in user (`tier >= 1`) has full access to `/dashboard`, `/cases`, `/items`, `/detect`, etc. Tier 2 (`require_verified`) is reserved strictly for Community (Release 2) and is not implemented yet (**S19**).
  - Admin endpoints and `/admin/auth/*` (`S13`) are not implemented yet.
- **Required frontend changes:**
  1. Remove `zagol_verified === "true"` gating from `/dashboard` in `canAccessDashboard` — require only `hasSession` (`zagol_session` cookie present), and verify live session state by calling `GET /api/v1/me` on mount in the dashboard shell (redirecting to `/login` on `401`).
  2. Keep `/admin` guarded (until `S13` lands, only accessible via explicit admin sign-in / feature flag; once `S13` ships, validate via `GET /api/v1/me` or admin profile endpoint rather than trusting spoofable JS cookies).
  3. On `logout()` (`useAuth.ts`), call `POST /api/v1/auth/logout` (or `/auth/panic` on emergency wipe). On Quick Exit (`useQuickExit.ts`), optionally fire-and-forget `navigator.sendBeacon` or keep purely instant synchronous `window.location.replace(...)` as `FR-SAF` requires zero delay, while clearing `sessionStorage`/in-memory keys.

### 3.2 Real Auth API Mapping (`frontend/src/lib/api/auth.ts` & UI pages)

| UI Action | Current Frontend Call (Broken) | Actual Backend Endpoint | Request / Response Contract |
|---|---|---|---|
| **Request SMS OTP** | `POST /auth/otp/request { phone }` | `POST /api/v1/auth/otp/request` | Req: `{ phone: string, language: "en" \| "am" \| "om" \| "ti" }` → `202 { sent: true, expires_in: 300 }` (In `dev`, `GET /api/v1/dev/outbox` shows synthetic SMS code) |
| **Verify SMS OTP (Sign in / Auto-create Tier 1)** | *(missing)* | `POST /api/v1/auth/otp/verify` | Req: `{ phone: string, code: "123456" }` → `200 MeOut` + cookies |
| **Code-only Register (Anon)** | `POST /auth/register` (KYC) | `POST /api/v1/auth/code/register` | Req: `{ secret: b64u(32..64B), language }` → `201 CodeRegisterOut` (`MeOut & { account_code: "XXXX-XXXX-XXXX-XXXX" }`) |
| **Code-only Login** | `POST /auth/login { phone, passcode }` | `POST /api/v1/auth/code/login` | Req: `{ account_code, secret: b64u(32..64B) }` → `200 MeOut` + cookies |
| **Telegram Login Widget** | *(static button)* | `POST /api/v1/auth/telegram` | Req: unchanged Telegram widget callback JSON (`id`, `auth_date`, `hash`, ...) → `200 MeOut` + cookies |
| **Fetch Current User** | *(none)* | `GET /api/v1/me` | `200 MeOut`: `{ id, pseudonym, tier, language, login_kinds, created_at }` |
| **Update Language / Pseudonym** | *(localStorage only)* | `PATCH /api/v1/me` | Req: `{ pseudonym?: string, language?: Lang }` → `200 MeOut` |
| **Sign Out / Sign Out All / Panic** | `POST /auth/logout` | `POST /api/v1/auth/logout` / `logout-all` / `panic` | `204` (`panic` revokes all sessions without deleting vault data) |
| **Delete Account & All Data** | `settings/page.tsx` only clears cookies | `DELETE /api/v1/me` | Req: `{ confirm: true }` (`X-CSRF-Token` required) → `204` (deletes all DB rows & S3 blobs) |
| **Active Sessions** | *(missing)* | `GET /api/v1/me/sessions` & `DELETE /api/v1/me/sessions/{id}` | `SessionOut[]` (`id, device_label, created_at, last_seen_at, current`) |
| **Consent Management** | *(checkbox only)* | `GET /api/v1/me/consents` & `POST /api/v1/me/consents` | `ConsentsOut { granted, available }`; toggle `{ purpose, granted }` (`deep_check`, `ocr_fallback`, `llm_image`, `telegram_ingest`, `insights`, `advocate_share`) |

**Note on `register/page.tsx`:** Currently `register/page.tsx` presents OTP + Fayda/Kebele ID upload + liveness selfie. Because Tier-2 verification (`S19`) is not yet built and `FR-REG-4` allows immediate Tier-1 access without ID submission, split registration cleanly:
- **Primary Tier-1 signup:** Phone OTP (`otp/request` + `otp/verify`), Telegram Login, or Anonymous Account Code (`code/register`) → immediate access to `/dashboard`.
- **Optional Tier-2 ID verification step:** Mark as "Coming Soon (for Community access)" until `S19` ships, or skip the unimplemented `/auth/register` call.

**`MeOut` → `UserSession` mapping (`frontend/src/types/index.ts`):**
- `userId` ← `me.id`
- `displayName` ← `me.pseudonym`
- `role` ← `"user"` (until `S13` admin roles arrive)
- `verificationStatus` ← `me.tier >= 2 ? "verified" : "unverified"` (and `tier` field added to `UserSession`)
- `locale` ← `me.language`

---

## 4. Zero-Knowledge Cryptography Alignment (Critical)

Frontend `frontend/src/lib/crypto/encryption.ts` (PBKDF2 + AES-256-GCM + standard base64) is **incompatible** with `Backend/docs/CRYPTO_CONTRACT.md` and `Backend/app/vault/`.

### 4.1 Dependency to Install in `frontend/`
Install **libsodium** with Argon2id (`pwhash`):
```bash
npm install libsodium-wrappers-sumo
npm install --save-dev @types/libsodium-wrappers-sumo
```

### 4.2 Exact Wire & Binary Contract (Must Match `Backend/app/vault/` & `app/auth/keybag.py`)

1. **Base64url Without Padding (`b64u`)**:
   - Every binary field (`public_key`, `wrapped_private_key`, `salt`, `title_ct`, `wrapped_item_key`, `sender_ct`, `sender_tag`, `signature`) uses RFC 4648 URL-safe base64 (`-` and `_`) with **no `=` padding**.
   - In libsodium: `sodium.to_base64(bytes, sodium.base64_variants.URLSAFE_NO_PADDING)` / `sodium.from_base64(str, sodium.base64_variants.URLSAFE_NO_PADDING)`.

2. **Key Bag (`GET/PUT /api/v1/me/keybag`)**:
   - Generate user vault keypair: `sodium.crypto_box_keypair()` (32B X25519 `publicKey` + 32B `privateKey`).
   - Wrap private key with PIN:
     - `salt = sodium.randombytes_buf(16)`
     - `kek = sodium.crypto_pwhash(32, pin, salt, opslimit, memlimit, sodium.crypto_pwhash_ALG_ARGON2ID13)`
     - `nonce = sodium.randombytes_buf(24)`
     - `wrapped_private_key = nonce || sodium.crypto_secretbox_easy(privateKey, nonce, kek)`
   - **Both `primary` and `alternate` slots are always required** (matching `KeyBagIn` in `Backend/app/auth/keybag.py`!):
     - If the user sets a duress PIN, `alternate` wraps a decoy X25519 keypair with the duress PIN.
     - Otherwise, `alternate` wraps a fresh dummy keypair with 32 discarded random bytes so request sizes remain identical.
   - `kdf_params`: `{ alg: "argon2id13", opslimit, memlimit, salt: b64u(salt) }`.
   - `expected_version`: `0` on initial creation, incremented on updates (`409 keybag_version_conflict` on stale updates).

3. **AAD Binding (`Backend/app/vault/crypto.py:build_item_aad`)**:
   - **Exact binary layout** (`48 + 18 = 66 bytes`):
     ```text
     b"zagol-item-aad-v1:"  (18 ASCII bytes)
     || uuidToBytes16(item_id)   (16-byte big-endian RFC 4122 bytes)
     || uuidToBytes16(case_id)   (16 bytes)
     || uuidToBytes16(user_id)   (16 bytes)
     ```
   - `item_id` must be client-generated UUIDv7 (or valid UUID) **before** encryption so `POST /api/v1/cases/{case_id}/items` can be retried/reordered safely while the server assigns `seq`.

4. **Salted Canonical Envelope & `item_hash` (`Backend/tests/helpers/vault_client.py`)**:
   - Build canonical envelope JSON (`content_b64`, `captured_at` formatted as `YYYY-MM-DDTHH:MM:SS.mmmZ`, `mime`, `sender`).
   - Generate `salt = randombytes(16)`.
   - Compute `item_hash = hex_lowercase(SHA-256(salt || canonical_envelope_utf8))` (64 lowercase hex chars).
   - Encrypt `salt || canonical_envelope_utf8` with XChaCha20-Poly1305:
     ```text
     item_key = randombytes(32)
     nonce    = randombytes(24)
     blob     = nonce || crypto_aead_xchacha20poly1305_ietf_encrypt(salt || envelope, aad, null, nonce, item_key)
     wrapped_item_key = crypto_box_seal(item_key, primary.public_key)  // 80 bytes
     ```
   - Optional sender privacy fields:
     - `sender_ct`: `nonce(24) || crypto_aead_xchacha20poly1305_ietf_encrypt(utf8(sender), aad || ":sender", null, nonce, item_key)`
     - `sender_tag`: 32-byte keyed HMAC-SHA256 of `sender` using a client-held HMAC key (allows grouping/filtering without exposing sender identity to the server).

5. **Hash Chain & Receipt Verification (`app/vault/chain.py`, `app/vault/receipts.py`)**:
   - Client can independently verify `GET /api/v1/cases/{id}/chain` responses:
     - `chain_hash_n = hex(SHA-256(utf8(prev_chain_hash + "|" + item_hash + "|" + utc_ms(captured_at))))` starting from `genesis_hash`.
     - Ed25519 signature (`signature`) over `b"zagol-receipt-v1:" || uuid16(case_id) || uint64be(seq) || bytes32(chain_hash) || ascii(utc_ms(received_at))` using `server_verify_key` (`sodium.crypto_sign_verify_detached`).

---

## 5. Endpoint-by-Endpoint Integration Specs

### 5.1 Anonymous & Deep Threat Detection (`frontend/src/lib/api/detector.ts`)

1. **Quick Anonymous Check (`POST /api/v1/detect`)**:
   - **Frontend sends:** `{ text: content }` (note: max `5000` chars; `extra="forbid"`, so **do NOT send** `platform`, `includesFinancialDemand`, or `includesIntimateMediaThreat`).
   - **Backend returns (`DetectResultModel`):**
     ```json
     {
       "categories": { "sextortion": 0.92, "threat": 0.41 },
       "severity": "critical",
       "confidence": 0.89,
       "reason_codes": ["PAYMENT_DEMAND", "PHOTO_EXPOSURE_THREAT"],
       "spans": [{ "start": 0, "end": 18, "reason_code": "PAYMENT_DEMAND", "signal": "..." }],
       "language": "en",
       "script": "latin",
       "is_quote_or_report": false,
       "needs_care": true,
       "abstain": false,
       "sources_used": ["rules", "stage1"],
       "model_versions": { "normalization": "...", "lexicon": "...", "stage1": "..." },
       "danger": null
     }
     ```
   - **Adapter mapping to `ResultCard`:**
     - `severity` ← `res.severity` (handle `"none"` cleanly in `SeverityBadge` too!)
     - `score` ← `Math.round(res.confidence * 100)`
     - `category` ← highest-scoring key in `res.categories` formatted for display
     - `indicators` ← localized labels mapped from `res.reason_codes` (or `explanation.reasons` from `/detect/deep`)
     - `recommendedActions` / `urgentWarning` ← use `/detect/deep` `explanation` templates when consented, or local localized templates for anonymous mode (`CLAUDE.md` rule 6).

2. **Consented Redacted Deep Check (`POST /api/v1/detect/redact-preview` → `POST /api/v1/detect/deep`)**:
   - Show redaction preview first (`POST /api/v1/detect/redact-preview { text, names_to_hide }`), then require explicit checkbox (`consent: true`) before calling `POST /api/v1/detect/deep { text, consent: true, names_to_hide, lang }`.
   - Returns `DeepDetectResultModel` including server-rendered `explanation` (`why_flagged`, `reasons`, `guidance`, `core_safety`, `code_red`, `danger_protocol`, `disclaimer`, `quick_exit_tip`, `helplines`, `fallback`, `needs_native_review`) and `degraded` / `redaction_counts`.

3. **Consented Server OCR Fallback (`POST /api/v1/detect/screenshot`)**:
   - Send `FormData` with `file` (`PNG`/`JPEG`/`WEBP`, max 5 MiB), `consent_send_image` (`"true"` — `403 consent_required` if false, `503 ocr_disabled` if disabled in server `.env`), `run_analysis` (`"false"` for preview step or `"true"`), optional `confirmed_text`, optional `names_to_hide`, `lang`.
   - Two-step UX: first call with `run_analysis="false"` to display `extracted_text` for user confirmation, then call with `confirmed_text` + `run_analysis="true"` (or call `/detect` / `/detect/deep` directly on confirmed text).

4. **On-Device Stage-1 Bundle (`GET /api/v1/models/stage1/latest` & `/manifest`)**:
   - Fetch once and cache in IndexedDB/Cache Storage (with `ETag` / `If-None-Match`) + verify Ed25519 signature over `manifest` before trusting weights (see `Backend/docs/STAGE1_INFERENCE.md`).

---

### 5.2 Evidence Vault (`frontend/src/lib/api/cases.ts` & `evidence/page.tsx`)

1. **Create Case (`POST /api/v1/cases`)**:
   - Encrypt title with user's public key → `{ title_ct: b64u(...), insight_opt_in: false }`.
   - Returns `CaseOut` (`201`): `{ id, title_ct, status, share_mode, insight_opt_in, genesis_hash, last_chain_hash, next_seq, item_count, created_at, updated_at }`.
2. **List / Get / Update / Delete Cases**:
   - `GET /api/v1/cases` → `CaseOut[]` (client decrypts `title_ct` in memory using unlocked `privateKey`).
   - `GET /api/v1/cases/{case_id}` → `CaseOut`.
   - `PATCH /api/v1/cases/{case_id}` → `{ title_ct?, status?: "open" | "archived", insight_opt_in? }`.
   - `DELETE /api/v1/cases/{case_id}` → `204` (removes DB rows, receipts, and S3 blobs).
3. **Append Encrypted Item (`POST /api/v1/cases/{case_id}/items`)**:
   - Backend expects **`multipart/form-data`** with **two parts**:
     - `file`: binary AEAD ciphertext `Blob` (`application/octet-stream`, max 16 MiB default)
     - `metadata`: JSON string matching `ItemMetadataIn`:
       ```json
       {
         "item_id": "0193...",
         "source": "app",
         "wrapped_item_key": "<b64u 80B>",
         "sender_ct": "<b64u or null>",
         "sender_tag": "<b64u 32B or null>",
         "captured_at": "2026-12-04T12:00:00.000Z",
         "category": "sextortion",
         "severity": "critical",
         "reason_codes": ["PAYMENT_DEMAND", "PHOTO_EXPOSURE_THREAT"],
         "item_hash": "<64 lowercase hex>",
         "mime": "image/png",
         "expected_seq": 0
       }
       ```
     - **Enum alignment (`frontend/src/types/index.ts`):**
       - `Case.category` / `ItemCategory` on backend is: `"sextortion" | "threat" | "harassment" | "doxxing_threat" | "stalking" | "impersonation" | "other"`. Rename/map legacy frontend `"ncii"` → `"sextortion"` or `"doxxing_threat"`, and `"live_stream_harassment"` → `"harassment"` (also noted in `Backend/docs/plan/000-backend-plan.md` G13!).
       - `Case.status` on backend is `"open" | "archived" | "shared"` (remove legacy `"triaged"`/`"escalated"`/`"resolved"` from `CaseStatus`, or keep triage status only on `shared_cases` when S13 lands).
       - `ItemMetadataIn` `source` is `"app" | "telegram" | "share"`.
   - On `409 seq_conflict`: fetch `GET /api/v1/cases/{id}` or `/chain` to read current `next_seq - 1`, then retry with updated `expected_seq` (note `ciphertext` does **not** need re-encryption because AAD uses `item_id`, not `seq`).
4. **List Items & Download Encrypted Blobs**:
   - `GET /api/v1/cases/{case_id}/items` (supports `?severity=&category=&source=&since=&until=&sender_tag=&limit=`) → `ItemOut[]`.
   - `GET /api/v1/items/{item_id}/blob` → raw ciphertext `ArrayBuffer`. Unseal `wrapped_item_key` → `crypto_aead_xchacha20poly1305_ietf_decrypt(..., buildItemAad(item_id, case_id, user_id))` → verify `SHA-256(salt || envelope) === item_hash` → parse envelope & display blurred by default (`FR-EVD-6`).
   - `DELETE /api/v1/items/{item_id}` → `204`.
5. **Chain & Receipts Verification (`GET /api/v1/cases/{case_id}/chain`)**:
   - Returns `genesis_hash`, `server_verify_key`, `key_id`, `chain_valid`, `broken_seq`, `items[]`, and `receipts[]`. Client verifies chain links and Ed25519 receipts locally.

---

## 6. Backend gaps the frontend is waiting on

| # | Change | Needed by |
|---|---|---|
| K1 | `GET /me/orgs` (memberships, role, MFA state) | F11 |
| K2 | `GET /telegram/status`, `POST /telegram/unlink` | Done (F8, 2026-12-05) |
| K3 | Client bundle export: normalization tables, rule lexicon, normalization golden vectors (done: `scripts/export_client_vectors.py`) | F3 |
| K4 | Content pack export (templates, helplines, KB, Code Red steps per language), replacing `scripts/sync-content.mjs` | F0 follow-up |
| K5 | `PACK_VERIFY_URL` set to the frontend `/verify` origin | F5 |
| K6 | Crypto interop vectors as JSON (key bag, item seal, sender fields, share re-wrap) | F0 follow-up, F10 |
| K7 | An opt-in she controls for the silent duress alert (for example a `duress_alert` consent purpose) that `POST /circle/duress` checks | F7 |

Until a slice is wired, keep the screen's demo data clearly labelled and never point a button at a route that does not exist.

---

## 7. Local Integration Setup & Verification Checklist

### Step 1: Start Backend Infrastructure & API
1. Copy `Backend/.env.example` to `Backend/.env` and ensure at minimum:
   - `APP_ENV=dev`
   - `CORS_ORIGINS=http://localhost:3000`
   - `API_PORT=8001` (port 8000 is used by another local project)
   - `OCR_ENABLED=true` (if testing `/detect/screenshot` in Docker)
2. Start Compose services (PostgreSQL + pgvector, Redis, MinIO, storage-init, API):
   ```powershell
   docker compose -f Backend/compose.yml --profile dev up -d --build --wait api
   ```
   *(Or run `make up && make migrate` inside `Backend/`)*
3. Verify API health:
   - `GET http://127.0.0.1:8001/healthz` → `200 {"ok":true}`
   - `GET http://127.0.0.1:8001/readyz` → `200` (postgres, redis, minio all ok)

### Step 2: Configure Frontend Environment
Create `frontend/.env.local`:
```env
BACKEND_ORIGIN=http://127.0.0.1:8001
NEXT_PUBLIC_API_BASE_URL=/api/v1
```
*(Requires the Next.js rewrite in `frontend/next.config.ts` so requests from `http://localhost:3000/api/v1/*` proxy same-origin to `http://127.0.0.1:8001/api/v1/*`.)*

Start the PWA:
```powershell
cd frontend
npm run dev
```

### Step 3: Recommended Code Refactor Order in `frontend/`
1. Add `rewrites` in `frontend/next.config.ts`.
2. Upgrade `frontend/src/lib/api/client.ts` (`FormData` content-type handling, `X-CSRF-Token` cookie read, single-flight `401` refresh, `Accept-Language`, `ApiError` RFC 7807 `problem+json` fields, `apiBlob`).
3. Fix `frontend/src/lib/auth/session.ts` & `frontend/src/middleware.ts` to rely on `zagol_session` + live `/api/v1/me` (aligning with `FR-REG-4` Tier 1) and update `frontend/src/types/index.ts` enums (`Category`, `CaseStatus`, `DetectResultModel`, `CaseOut`, `ItemOut`).
4. Replace `frontend/src/lib/crypto/encryption.ts` with `libsodium-wrappers-sumo` implementing `CRYPTO_CONTRACT.md` §3 + §5 (`keybag`, `SealedBox`, `XChaCha20-Poly1305`, `aad = "zagol-item-aad-v1:" || item_id || case_id || user_id`, salted `item_hash`, Ed25519 receipt verification).
5. Wire real API calls on:
   - `(public)/login` & `(public)/register` (`auth.ts` → `/auth/otp/*`, `/auth/code/*`, `/auth/telegram`, `/me/keybag`)
   - `(public)/detector` (`detector.ts` → `/detect`, `/detect/redact-preview`, `/detect/deep`, `/detect/screenshot`)
   - `(user)/dashboard/evidence` (`cases.ts` → `/cases*`, `/items*`)
   - `(user)/dashboard/settings` (`PATCH /me`, `POST /me/consents`, `POST /auth/panic`, `DELETE /me`)

### Step 4: End-to-End Integration Smoke Test
- Sign up via `POST /api/v1/auth/otp/request` + read dev code from `GET /api/v1/dev/outbox` + verify via `POST /api/v1/auth/otp/verify` → confirm `zagol_session`, `zagol_refresh`, `zagol_csrf` cookies exist and `GET /api/v1/me` returns `200`.
- Create key bag (`PUT /api/v1/me/keybag`, `expected_version: 0`) with both `primary` and `alternate` slots → confirm `GET /api/v1/me/keybag` unwraps cleanly with PIN.
- Run anonymous check on `/detector` (`POST /api/v1/detect`) → confirm threat score/reason codes render with zero storage.
- Create case (`POST /api/v1/cases`), encrypt & upload item (`POST /api/v1/cases/{id}/items`), fetch `GET /api/v1/items/{id}/blob`, decrypt locally, verify `GET /api/v1/cases/{id}/chain` (`chain_valid: true` + valid Ed25519 receipt), then delete item/case and verify `404` on blob fetch.

### Step 5: Automated checks

```bash
npm run check        # typecheck, lint, API types fresh, content pack fresh, unit tests
npm run build        # production build + service worker
npm run test:e2e     # Playwright privacy audits against the production build on port 3100
```

The e2e suite registers one code account per run. The backend allows 5 code registrations per
client per hour, so repeated runs within an hour can hit `429 rate_limited`; wait, or clear the
local dev counter: `docker compose exec redis redis-cli --scan --pattern 'rl:auth-code-reg:*'`
then `DEL` the key (local dev only).

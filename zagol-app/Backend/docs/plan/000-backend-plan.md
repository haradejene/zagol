# 000: Backend plan (Prompt 0, approved 2026-12-04)

## Context
Prompt 0 of `docs/BUILD_PROMPTS.md`: review the SRS (v1.0), ARCHITECTURE and AI_SPEC before any code is
written, so that conflicts are settled once and the slices are built in the right order.
I read CLAUDE.md, ARCHITECTURE.md and AI_SPEC.md in full, plus SRS 1.4, 3, 4, 7, 8, 9, 12. I also read the
existing frontend (`../frontend/src/lib/api`, `src/lib/crypto`, `src/lib/hashing`, `src/types`).

**When you approve:** I write this content to `docs/plan/000-backend-plan.md`. I also create
`docs/PROGRESS.md` with the slice list in §2 and a "Decisions" table filled from your answers to §4.
No code is written in this step.

---

## 1. Backend scope in my own words
1. A FastAPI modular monolith that serves a PWA, a Telegram bot, a USSD/SMS gateway and an advocate portal.
2. It is **blind to evidence**:
   - Vault items reach it as ciphertext sealed to her X25519 public key.
   - It stores hash chains and signs receipts, so tampering can be proven without plaintext.
3. Plaintext exists only in memory during one request: bot forwards, consented deep checks, pack rendering and admin AI. It is never logged, cached, queued or stored.
4. Detection is hybrid:
   - Rules and a Stage-1 char-n-gram model are exported as a signed bundle for the browser, and reused server-side by the bot and USSD.
   - A consented, redacted Stage-2 LLM adds a deeper check.
   - Fusion combines them, and human-written templates produce every word a survivor reads.
5. Trust tiers: Tier 0 anonymous, Tier 1 pseudonymous (OTP, Telegram or code-only), Tier 2 verified, which is needed only for the community.
6. Survivor-side features: Photo Shield (hashes only), Code Red takedown packs (she sends them herself), Stalking Check-up (stateless), assistant (RAG over a curated knowledge base, stateless) and Trusted Circle alerts (content-free).
7. Advocate side: per-case explicit sharing, re-sealed to org members' keys; anonymous case-code threads; org-scoped admin API; append-only audit; subscription-gated admin AI.
8. Impunity Map: k-anonymous aggregates with no identifiers.
9. Every slice ships with tests, a growing privacy canary suite and an eval harness. All data is synthetic.

## 2. Module dependency order and proposed slice order

**Dependency graph** (A → B means B needs A):
```
core → db(base) → auth+keybag → vault → packs/verify
                               ↘ telegram(link) ─┐
ai.normalize/rules → stage1 → stage2/fusion/templates → telegram(classify) → circle(alerts via bot)
vault + auth + org keys + stage2 → advocate (+admin AI) → insights(funnel)
templates → channels(USSD/SMS), codered, stalking        kb + stage2 → assistant
```

**Proposed order, compared with BUILD_PROMPTS (BP):**

| Slice | Content | BP # | Change vs BP |
|---|---|---|---|
| S1 | Scaffold, compose, Makefile, CI | 1 | CI goes in the **repo root** `.github/` with `working-directory: Backend` (see §3, G1) |
| S2 | Core platform + **canary harness and scanner self-test** | 2 | Canary infra moves here from 21 so every slice adds flows to it |
| S3 | DB base: users, auth_identities, sessions, consents, key_bags, audit_logs, DB roles | 3 | Only core tables. **Each later slice adds its own migration**, so the schema isn't frozen before the fixes in §3 land |
| S4 | Auth, tiers, consent, key bags (+ decoy key bag, panic/logout-all) + `docs/CRYPTO_CONTRACT.md` for the frontend | 4 | Adds the duress and panic pieces (G7) and the crypto contract the frontend needs early |
| S5 | Vault core: cases, items, chain, receipts | 10 | **Moved up.** It carries the 30% Safety criterion, and the frontend's crypto work is the longest lead time |
| S6 | Packs + verification | 11 | Moved up with the vault |
| S7 | AI foundation: normalize, langid, rules, lexicon | 5 | |
| S8 | Stage-1 train, export, serve | 6 | Runtime inference uses numpy only; sklearn stays a training/dev dependency |
| S9 | Redaction, LLM client, Stage 2, fusion, templates, `/detect/deep` | 7 | |
| S10 | Telegram bot (link, forward, flag-only groups) | 12 | Group Hash-Shield is deferred (it's Release 2) |
| S11 | Photo Shield, Code Red, Stalking | 13 | Group blocklist deferred (FR-TG-8/HSH-9 are Release 2) |
| S12 | Circle: invite, "I need help", silent duress alert, Danger Protocol (`danger.py` from BP 9) | 15 | **Take-over mode deferred** (FR-CIR-3 is Release 2 per SRS 9.2) |
| S13 | Advocate pipeline, admin API, audit, subscriptions, admin AI, `risk.py` | 16 | Risk score pulled in from BP 9 (used by triage and packs) |
| S14 | Assistant with RAG | 14 | |
| S15 | Impunity Map | 18 | |
| S16 | Channels: USSD, SMS, content | 19 | Can move earlier if we're short on time; it's cheap and visible in the demo |
| S17 | Screenshot OCR fallback | 8 | Moved later; on-device OCR is the default path |
| S18 | Eval harness + CI gates | 20 | Bootstrap metrics already exist from S8; this adds gates |
| S19 | Tier 2 verification (simulated) | 17 | Low priority: the community (M14) isn't in Release 1 |
| S20 | Security and privacy hardening | 21 | |
| S21 | Demo seed, E2E, OpenAPI, README | 22 | Demo step 13 must **not** delete the account (G8) |

**Deferred to Release 2 unless we have spare time:** take-over mode, group Hash-Shield, vouching,
pile-on (FR-DET-12, S), extractor (not in the SRS), summarize-safe (FR-EVD-6, S), and community (M14).
None of these appear in SRS 9.1.

## 3. Conflicts, gaps and risks

### Conflicts between documents
- **C1. Stage-2 cache vs "never cached".** AI_SPEC §7 has an in-memory LRU keyed by HMAC(content) with a 5-minute TTL. ARCH §2.3 says content is never cached, and BP 7(f) half-acknowledges this.
  → Remove the cache. Hit rates would be tiny, and it's a privacy liability.
- **C2. Plaintext in jobs.** ARCH §7 lists OCR fallback, Stage-2 calls and PDF rendering as `arq` jobs, while saying plaintext goes through "an in-memory path, never Redis". No such path exists between processes.
  → Content work runs **inside the request** (asyncio with timeouts, threadpool for CPU work). `arq` is only for jobs carrying ids and metadata.
- **C3. Audit log can't be updated or deleted, yet has a 12-month retention (SRS 8.2), and account deletion cascades.**
  → audit_logs has **no FK cascade**: the actor is a pseudonymous id. A separate `maintenance` DB role does only the time-based purge.
- **C4. FR-EVD-3 (per-user server key) vs ARCH §5 (seal to her public key).** The ARCH version is better.
  → Update SRS FR-EVD-3 and NFR-SEC-2 wording (ARCH §12.1) when this plan is approved.
- **C5. Panic wipe vs BP 22.** BP 22 says "panic wipe = account/session cleanup". FR-SAF-5 says the server copy **stays recoverable**.
  → Panic = revoke all sessions plus client-side wipe. Data is never deleted.
- **C6. Extractor runs on "original text".** AI_SPEC §11 seems to bypass CLAUDE rule 5 (redact before LLM).
  → The LLM always sees redacted text. The server swaps placeholders (`[HANDLE_1]`) back from the in-request map after the LLM returns.
- **C7. Local-language synthetic data.** CLAUDE says "do not invent local-language phrases", while AI_SPEC §12 lets the LLM draft them.
  → LLM drafts live only in `data/benchmark/drafts/` with `needs_native_review`. They never go into the lexicon. Any metrics trained on them are labelled "unreviewed".
- **C8. API prefix.** ARCH uses `/v1`; the frontend calls `/api/v1`.
  → Mount at `/api/v1`.
- **C9. Session transport.** BP 4 uses access JWTs plus refresh tokens; the frontend uses cookies (`credentials: "include"`, `zagol_session`).
  → Use opaque session tokens in httpOnly, Secure, SameSite=Lax cookies, with CSRF double-submit. Revocation is trivial. Drop `JWT_ISSUER`.

### Gaps (missing from the documents)
- **G1. Monorepo.** The backend is `zagol-app/Backend` (capital B), not a standalone `zagol-backend` repo. GitHub Actions only runs from `zagol-app/.github/workflows`, and pre-commit has to live at the repo root as well.
- **G2. No pack/manifest table.** `GET /verify/{code}` needs a stored `code → manifest` mapping.
  → Add a `packs` table: code, case_id, manifest_json (metadata only), manifest_sig, pdf_sha256, issued_at.
  Also, the code alone proves the *chain*, not the *PDF bytes*: someone could change the visible text and keep the code. Store `pdf_sha256` and let the verify page hash a dropped PDF in the browser.
- **G3. Chain hash details are underspecified.** Byte encoding of `captured_at` isn't defined. The client computes the chain hash, but the bot path is computed by the server. An offline queue (FR-CHN-1) racing with bot items will fork the chain.
  → **The server is the sequencer.** It computes `chain_hash` canonically from (prev, item_hash, captured_at as RFC 3339 UTC with milliseconds), assigns `seq`, signs the receipt, and the client verifies.
  → AAD binds `(item_id, case_id, user_id)` with a client-generated UUIDv7 `item_id`, **not `seq`**. Otherwise a reordered offline queue would force re-encryption.
- **G4. Confirmation attack on item hashes.** `item_hash = SHA-256(plaintext)` stored in clear lets anyone holding a guessed message (for example the abuser, after a breach) confirm she saved it.
  → `item_hash = SHA-256(salt‖canonical_envelope)`, with a 16-byte random salt kept inside the ciphertext and printed in the pack. Third-party verification still works.
- **G5. Risk score and auto-grouping inputs don't exist server-side.**
  - `risk.py` needs sender hash, reason codes and timestamps. FR-EVD-5 auto-groups by sender. The sender is encrypted (`sender_ct`).
  → Add `sender_tag` = HMAC(client-only key, sender), computed **in the browser**. Add `reason_codes` (an enum array, not content) on `evidence_items`. Grouping happens client-side.
  - `category`/`severity` stored in clear is metadata leakage, but FR-EVD-1 requires it. Record this as an explicit decision.
- **G6. Admin inbox sorting (FR-AIA-1).** Triage output has nowhere to live.
  → Store only `severity`, `risk_band`, `action_ids` and `triaged_at` on `shared_cases`. The free-text reason is returned to the advocate's browser only, or encrypted to org members.
- **G7. Duress PIN and decoy vault (FR-SAF-4, Must) aren't in ARCH or BP.**
  → `key_bags` gets a second, indistinguishable `decoy` wrapped key and a decoy case set. `POST /circle/alert` accepts `kind=duress` and returns exactly the same response as a normal alert (FR-CIR-4).
- **G8. Web push (FR-SAF-6, FR-RED-8 reminders) has no transport in ARCH.**
  → Add `pywebpush` with VAPID, fixed neutral text, and a `push_subscriptions` table. Release 1 could rely on the Telegram bot for reminders only (decision 11).
- **G9. Under-18 handling (FR-HSH-8).** The server has no age.
  → She self-declares at the Photo Shield entry point. Enforcement is client-side, and the server refuses hash registration when the flag is `under_18`.
- **G10. Insights funnel without ids.** `insight_events` has no case link, so "reported → referred → resolved" can't be tracked per case.
  → Emit a separate, unlinkable stage event on each status change of an opted-in case. `region_coarse` is chosen by her at opt-in; the server never infers location.
- **G11. Advocate consent wording.** The FR-SUB-2 preview must say the organisation may run AI triage on what she shares (FR-AIA-8). It's missing from the templates.
- **G12. Trusted contacts and take-over.** Take-over needs the contact to have an account and key bag. Alert-only contacts don't. This is deferred with take-over, but the model needs a nullable `contact_user_id`.
- **G13. The frontend contract is v0.1.**
  - Old flows: ID required for sign-up, passcode login, plaintext `title`/`notes`, server-side PDF export.
  - Old enums: `ncii`, `triaged`, and others.
  - Old crypto: PBKDF2 plus AES-GCM, with no X25519.
  - ARCH requires **libsodium.js** in the browser (sealed boxes, XChaCha20-Poly1305, Argon2id). WebCrypto can't do sealed boxes portably.
  → `docs/CRYPTO_CONTRACT.md` in S4, `openapi.json` every slice, and a mismatch list handed to the frontend.

### Risks
- **R1. Stage-1 parity in JS.** The frontend must reproduce normalization (homophone folding, Latin phonetic keys) exactly.
  → Put the normalization tables in the bundle as data, and make the golden vectors include normalized strings as well as probabilities.
- **R2. Metrics will look inflated.** Template-generated bootstrap data is trivially separable, so the first numbers will look great.
  → Reports say "synthetic, unreviewed" in their header (NFR-AI-4: "report honestly").
- **R3. Shared IPs.** Ethio Telecom uses carrier-grade NAT, so IP-keyed rate limits will lock out innocent users.
  → Key limits on a device token plus IP, with generous IP-only ceilings.
- **R4. LLM vendor zero-retention** must be contractually confirmed before any live Stage-2 call (Appendix B). Until then `LLM_PROVIDER=fake`. Default models from env: `LLM_MODEL_FAST=claude-haiku-5-5`, `LLM_MODEL_SMART=claude-sonnet-5-5`.
- **R5. Screenshots can't be redacted.** Sending an image to an LLM (AI_SPEC §7) skips redaction. FR-DET-10's server fallback should be Tesseract on our server; the LLM-vision path needs a separate, explicit "this image will not be redacted" consent.
- **R6. Heavy images.** `sentence-transformers` pulls in torch (~2 GB). WeasyPrint plus Tesseract add Pango and fonts. That means slow CI and a large image.
- **R7. Org key turnover.** New advocates can't read old cases without a re-wrap, which is an operational risk for the pilot. Document it and add a re-wrap flow in Release 2.
- **R8. Telegram bots can't message users who haven't pressed Start.** The circle invite must go through a bot deep link first, which is already in BP 15.
- **R9. Hotlines.** The EWLA number in CLAUDE.md and the referral directory must be marked `TODO: verify` until checked (Appendix B).
- **R10. Scope vs time.** 21 slices is a lot for a hackathon. The deferrals in §2 and decision 1 control this.

## 4. Decisions I need from you (recommended default in **bold**)
1. **Time budget and scope:** **Release 1 only (SRS 9.1), with the deferrals listed in §2.**
2. **API prefix:** **`/api/v1`** (matches the frontend).
3. **Sessions:** **opaque tokens in httpOnly cookies + CSRF**, rather than JWT.
4. **Pack PDF:** **server renders in memory (WeasyPrint)**, text items by default; screenshots included only when she ticks them. The alternative is client-side rendering, which is more private but more frontend work.
5. **Chain sequencing:** **server computes chain_hash and assigns seq; AAD uses item_id.**
6. **Salted item hash (G4):** **yes.**
7. **Server-side Stage-1 `/detect` and `/ingest`:** **internal use only** (bot, USSD and an explicit "check on server" fallback with notice). The PWA uses on-device Stage 1 and client-side encryption for share-in. This keeps the judges' network-tab proof clean.
8. **Screenshot fallback:** **server Tesseract only in Release 1**; LLM vision deferred.
9. **Remove the Stage-2 cache (C1):** **yes.**
10. **Photo hash algorithm:** **dHash (matches the frontend) behind an `algo` field**; PDQ later for StopNCII (FR-HSH-5).
11. **Web push in Release 1:** **no.** Reminders and alerts go via Telegram; push lands in Release 2.
12. **Frontend crypto:** **frontend adopts libsodium.js** per `CRYPTO_CONTRACT.md`. Needs the frontend owner's agreement.
13. **CI location:** **`zagol-app/.github/workflows/backend.yml`** with path filters on `Backend/**`.
14. **Migrations:** **per slice** (not every table in S3).
15. **Slice order:** **as in §2** (vault moved before AI).

## 5. Library changes (everything else in ARCH §1 stays)
- **`sentence-transformers` → `fastembed` (ONNX runtime)** with a multilingual small model; confirm Amharic coverage in S14. This avoids torch, keeping the image and CI small.
- **No JWT library**, because of decision 3. Opaque tokens use `secrets` plus HMAC.
- **Argon2id comes from PyNaCl's `nacl.pwhash`**, which is already a dependency. No `argon2-cffi`.
- **scikit-learn and joblib become a `train` dependency group**, not runtime. Runtime Stage 1 is pure numpy over the exported JSON, which is the same artifact the browser uses, so parity is guaranteed.
- **Add `segno`** (pure-Python QR code for packs), **`pypdf`** (dev, PDF text extraction in tests) and **`pywebpush`** (only when push is enabled).
- **Rate limiter is our own Redis Lua sliding window**, not a library.
- Keep WeasyPrint (subject to decision 4), pytesseract, aiogram 3, PyNaCl, `cryptography`, the Anthropic SDK and `arq`.

## 6. Test strategy

**Layers:** unit (pure functions), integration (httpx against the app, real Postgres, Redis and MinIO from Compose; GitHub service containers in CI), property (hypothesis), AI (FakeLLM fixtures plus eval), e2e (demo script), and privacy (canary). Each slice must keep `make lint test canary` green.

| Slice | Key tests |
|---|---|
| S1 | `/healthz` and `/readyz`, with a dependency down → 503 |
| S2 | Scrubber removes planted phone, email, URL and token from logs; problem+json shape; rate limiter windows; calendar table (incl. 2026-09-11 = 1 Meskerem 2019, Pagume 6 in leap years); **canary scanner self-test**: a test-only leaky endpoint must be caught |
| S3 | Migrations up and down on an empty DB; app role can't UPDATE or DELETE `audit_logs`; maintenance role can purge by age only |
| S4 | Each login path; Telegram replay and stale `auth_date` rejected; OTP brute-force lockout; session revoke and logout-all; tier gates (FR-REG-4 matrix: every safety route works at Tier 1); decoy key bag indistinguishable in API responses; `DELETE /me` leaves zero rows and blobs |
| S5 | Sealed-box round trip via `tests/helpers/client.py`; hypothesis: alter, reorder, drop or insert → verify fails at the exact seq; concurrent appends → one wins, the other gets 409; receipts verify; case delete removes blobs |
| S6 | Ge'ez survives into the PDF text layer (pypdf); tampered manifest, removed item and altered PDF bytes are all detected; tmp dir unchanged after render |
| S7 | Golden normalization per script; idempotency (hypothesis); folding checked against Ethiopic code points; span map round trip; rule-combination table |
| S8 | Golden vectors within 1e-3; bundle under 1.5 MB gzipped; manifest signature verifies; family-split leakage check |
| S9 | Outbound FakeLLM payload has no raw PII; injection suite; timeout or bad JSON → Stage 1 with `degraded: true`; fusion tables; explanation text equals the template |
| S10 | Recorded Telegram update fixtures (link, forward, group flag, unlink, delete_all); bad webhook secret → 403; reply under 10 s |
| S11 | Bit-flipped hash near-matches; any image bytes rejected; `under_18` refusal; takedown pack per platform and language with fallback; stalking evaluator table |
| S12 | Invite, accept and revoke; alert payload contains no content and no location; duress response identical to normal; 30-day purge (freezegun) |
| S13 | Cross-org access denied; **anonymous share: every admin response field checked for identity**; withdraw removes payloads; 402 without subscription; audit row per sensitive action; TOTP enforced |
| S14 | Assistant red-team suite; urgent danger → template with **zero** LLM calls; citations present; nothing persisted |
| S15 | Cells below k suppressed, including differencing across overlapping filters; events contain no ids |
| S16 | Menu path per language; session TTL; raw phone never in Redis |
| S17 | OCR on generated Noto images; EXIF stripped; no bytes persisted |
| S18 | Report generated; a deliberately degraded fixture fails the gates |
| S20 | Full threat-model tests (SRS 7.7), security checks, latency smoke |

**How the privacy canary works (`tests/privacy/`, `make canary`):**
1. **Registry:** `tests/privacy/flows.py` holds one entry per content-handling flow (detect, deep, ingest, telegram, vault, packs, share, thread, assistant, alerts, USSD...). **Each slice registers its flows**, so coverage grows over time instead of arriving all at once in S20.
2. **Canaries:** each run creates unique markers (`ZGCANARY-<uuid>`) and plants them in every content field. Variants include a canary phone number (`+2519…`), email, URL, Telegram handle, and a Ge'ez-wrapped form.
3. **Sinks scanned after all flows run:**
   - captured structlog and uvicorn output;
   - a `pg_dump` (including bytea decoded as text);
   - every Redis key and value, including `arq` job payloads;
   - every MinIO object;
   - all HTTP error bodies and headers;
   - the tmp dir diff;
   - the FakeLLM outbound log.
4. **What is searched for:** the plain canary plus its lowercase, base64, hex and URL-encoded forms. Ciphertext can't match.
5. **Rules:** any hit fails, except that the FakeLLM payload may contain the message canary but never the PII canaries (proves redaction).
6. **Self-test:** a test-only endpoint that deliberately leaks must make the scanner fail. This proves the scanner works.

## Verification of this step
- After approval: `docs/plan/000-backend-plan.md` and `docs/PROGRESS.md` exist, and the decisions table holds your answers.
- If you accept C4, update SRS FR-EVD-3 and NFR-SEC-2 wording, and add the ARCH §12 additions (packs table, sender_tag/reason_codes, decoy key bag, `/api/v1`, cookie sessions). That's a docs-only change.
- Next session: Prompt 1 (S1 scaffold).

# ARCHITECTURE: Zagol backend

Companion to `docs/SRS.md`. The SRS says what; this file says how. Where this file refines the SRS it
is listed in section 12. Language and library choices are defaults: change them only through a
written plan.

## 1. Stack

| Concern | Choice | Notes |
|---|---|---|
| Language / API | Python 3.12, FastAPI, Pydantic v2 | Async everywhere |
| DB | PostgreSQL 16 + pgvector | SQLAlchemy 2 async, Alembic migrations |
| Cache / queue / rate limits | Redis 7, `arq` workers | No content in Redis |
| Object storage | S3 API (MinIO in dev) | Ciphertext blobs only |
| Crypto | PyNaCl (libsodium), `cryptography` | Sealed boxes, Ed25519, AES-GCM |
| Telegram | aiogram 3 (webhook mode) | Webhook secret token verified |
| AI | Provider-agnostic `LLMClient`; default Anthropic SDK | Models set by env, see AI_SPEC |
| Stage-1 ML | scikit-learn, numpy, joblib | Exported as JSON for the browser |
| OCR (server fallback) | Tesseract (`amh`, `tir`, `eng`) via pytesseract | On-device OCR is the default |
| Embeddings (RAG) | `sentence-transformers` multilingual model, local | Keeps KB queries private |
| PDF | WeasyPrint + Noto Sans Ethiopic | Needs fonts-noto in the image |
| Tests | pytest, hypothesis, httpx, freezegun | Canary privacy tests mandatory |
| Quality | ruff, mypy, bandit, pip-audit, pre-commit | CI gates |
| Packaging | uv, Docker Compose | `make` wraps everything |

## 2. Principles

1. Device first, server second. Anything the client can do privately, it does.
2. The server is blind to evidence: ciphertext only, keys never leave the client.
3. Content is radioactive: never logged, cached, queued or put in traces.
4. Explainable and reviewable AI: reason codes, confidence, human review for consequences.
5. Modular monolith: strict module boundaries, no cross-module DB access (call the module's service).

## 3. Repo layout

```
zagol-backend/
  CLAUDE.md
  docs/ (SRS.md, ARCHITECTURE.md, AI_SPEC.md, BUILD_PROMPTS.md, PROGRESS.md, plan/, openapi.json)
  app/
    main.py  api_router.py
    core/ (settings.py logging.py scrubber.py security.py ratelimit.py errors.py i18n.py
           ethiopian_calendar.py ids.py time.py)
    db/ (base.py session.py models/*.py migrations/)
    auth/ (router.py service.py telegram_login.py otp.py sessions.py rbac.py consent.py keybag.py totp.py)
    ai/ (normalize.py langid.py rules.py lexicon.py stage1.py redaction.py llm.py prompts/ stage2.py
         fusion.py templates.py extract.py pileon.py risk.py danger.py assistant/ triage/ eval/ router.py)
    vault/ (router.py service.py crypto.py chain.py receipts.py packs.py verify.py)
    telegram/ (bot.py handlers.py groups.py linking.py)
    photo/ (hashes.py service.py codered.py takedown.py router.py)
    stalking/ (engine.py questions.py router.py)
    circle/ (service.py alerts.py danger.py router.py)
    advocate/ (orgs.py sharing.py threads.py admin_router.py audit.py subscriptions.py ai_gate.py)
    insights/ (aggregate.py kanon.py router.py)
    channels/ (ussd.py sms.py content.py)
    workers/ (arq tasks)
  data/
    lexicon/ (amh.yaml amh_latn.yaml orm.yaml tir.yaml eng.yaml variants/)
    kb/ (markdown knowledge base with front matter)
    benchmark/ (synthetic JSONL, dataset card)
    templates/ (guidance, takedown, stalking, ussd per language)
  models/ (stage1 artifacts, manifest.json, signature)
  scripts/ (generate_synthetic.py train_stage1.py export_stage1.py seed.py demo_e2e.py)
  tests/ (unit/, integration/, e2e/, privacy/, ai/)
  docker-compose.yml  Dockerfile  Makefile  pyproject.toml  .env.example
```

## 4. Data model (PostgreSQL)

Types: `uuid` PKs (v7 if available), `timestamptz` UTC, `bytea` for binary. Every table has
`created_at`; mutable tables have `updated_at`. Foreign keys with `ON DELETE CASCADE` where the SRS says
deleting data must delete everything.

- **users**: id, pseudonym, tier (0,1,2), language, trust_level, status, created_at. No real name.
- **auth_identities**: id, user_id, kind (`telegram`,`phone`,`code`), identifier_hash (HMAC), secret_hash
  (argon2id, for `code` kind), verified_at. Phone numbers stored only as HMAC plus optional encrypted value.
- **sessions**: id, user_id, refresh_hash, device_label, created_at, last_seen, expires_at, revoked_at.
- **consents**: id, user_id, purpose, state, created_at, revoked_at.
- **key_bags**: user_id (pk), public_key (bytea, X25519), wrapped_private_key (bytea), kdf_params (jsonb),
  recovery_wrapped_private_key (bytea, nullable), version. Server cannot decrypt the private key.
- **cases**: id, user_id, title_ct (bytea, encrypted), status, share_mode, insight_opt_in, created_at.
- **evidence_items**: id, case_id, seq, source (`app`,`telegram`,`share`), ciphertext_ref (object key),
  wrapped_item_key (bytea, sealed box), sender_ct (bytea, encrypted), captured_at, category, severity,
  item_hash (sha256, hex), chain_hash (sha256, hex), prev_chain_hash, size_bytes, mime.
- **chain_receipts**: id, case_id, seq, chain_hash, received_at, signature (Ed25519), key_id.
- **protected_hashes**: id, user_id, algo, hash (bytea), label_ct, created_at, share_with_groups (bool).
- **group_blocklists**: id, telegram_chat_id_hash, enabled, created_by (user_id), created_at.
- **takedown_logs**: id, case_id, platform, sent_at, followup_at, note_ct.
- **trusted_contacts**: id, user_id, channel (`telegram`,`phone`), contact_hash, contact_ct, state
  (`invited`,`accepted`,`revoked`), takeover_scope (jsonb), created_at.
- **alerts**: id, user_id, kind, sent_at, delivered_at. **No content.** Purged after 30 days.
- **telegram_links**: id, user_id, telegram_user_id_hash, chat_id_ct, linked_at, unlinked_at.
- **organizations**: id, name, status, created_at. **org_members**: id, org_id, user_id, role
  (`advocate`,`manager`), totp_secret_ct, public_key (X25519).
- **subscriptions**: id, org_id, plan (`free`,`pro`,`insights`,`enterprise`), status, period_start, period_end.
- **shared_cases**: id, case_id, org_id, share_mode, case_code, owner_ref (HMAC for anonymous), status,
  shared_at, withdrawn_at. **shared_payloads**: id, shared_case_id, member_id, wrapped_item_key,
  ciphertext_ref (content re-sealed to each org member).
- **case_messages**: id, shared_case_id, sender (`survivor`,`advocate`), body_ct, sent_at.
- **verification_records**: id, user_id, route, result, match_score, reviewer_id, decided_at. Images live
  in the isolated bucket with TTL, never in this DB.
- **audit_logs** (append-only; DB role has INSERT only): id, actor_kind, actor_id, action, target_kind,
  target_id, at, meta (jsonb, no content).
- **insight_events**: internal row id, org_id (tenant boundary only), abuse_type, severity, platform,
  region_coarse, week, language, synthetic. No user/case ids, no free text. `zagol_app` may INSERT;
  `zagol_analytics` may SELECT only the organization selected through transaction-local RLS context.
- **lexicon_entries**: id, language, pattern, kind, weight, reason_code, status (`proposed`,`approved`),
  reviewer_notes, needs_native_review.
- **kb_documents / kb_chunks**: doc id, title, source, language, last_updated, chunk text, embedding vector.
- **feedback**: id, result_id_hash, correction_label, language, created_at. Content only with opt-in.
- **model_registry**: id, name, version, sha256, signature, created_at, active.

Indexes: users(pseudonym), auth_identities(kind, identifier_hash) unique, evidence_items(case_id, seq)
unique, shared_cases(org_id, status), case_messages(shared_case_id, sent_at), audit_logs(at),
kb_chunks embedding (HNSW or ivfflat).

## 5. Crypto design (zero-knowledge vault)

**Keys**
- Each user has an X25519 keypair created in the browser. The public key is stored in `key_bags`.
  The private key is wrapped with a key derived from her PIN (Argon2id, parameters stored) and, optionally,
  a recovery phrase. The server stores only wrapped keys.
- Each org member has their own X25519 keypair (same rules, passphrase-derived).
- The server has an Ed25519 signing key (KMS/secret manager) for **receipts** and model manifests.

**Writing an item (app path)**
1. Client generates a random 32-byte item key, encrypts the content (XChaCha20-Poly1305 or AES-256-GCM),
   computes `item_hash = SHA-256(plaintext)`.
2. Client seals the item key to her public key (sealed box) -> `wrapped_item_key`.
3. Client computes `chain_hash_n = SHA-256(chain_hash_{n-1} || item_hash || captured_at)`; `chain_hash_0` is
   a case-specific genesis value.
4. Client uploads ciphertext (blob) and metadata. Server checks sequence and **signs a receipt**:
   `Ed25519(case_id || seq || chain_hash || received_at)`.

**Writing an item (Telegram or ingest path)**
Server receives plaintext transiently, classifies it, computes `item_hash`, encrypts with a fresh item key,
seals that key **to her public key** (server uses her stored public key), stores ciphertext, **discards
plaintext**. No per-user server key exists. This replaces SRS FR-EVD-3's server-held key idea.

**Sharing with an advocate**
Client unseals item keys, re-seals to each recipient org member's public key (multi-recipient), uploads
`shared_payloads`. For anonymous sharing, `owner_ref` is an HMAC and the portal never receives identity.
New org members cannot read old cases unless an existing member re-wraps (explicit, audited).

**Pack and verification**
- Pack manifest = list of (seq, item_hash, captured_at, chain_hash, receipt signature) + case metadata.
- The PDF is rendered from client-supplied plaintext **in memory only** (`POST /v1/packs/render`, no
  persistence) or rendered client-side. The server signs the manifest.
- `verification_code` = base32 of the first 10 bytes of `SHA-256(final_chain_hash || manifest_signature)`
  with a check digit. `GET /v1/verify/{code}` and `POST /v1/verify` (manifest upload) return: chain valid,
  receipts valid, signer key id, time. They never need plaintext.
- Tamper test: editing or removing any item breaks `chain_hash`; verification fails with a precise `seq`.

**Libraries and rules**: use libsodium primitives; no home-made crypto; constant-time compares; zeroize
keys where possible; random from OS CSPRNG; AAD binds ciphertext to (case_id, seq, user_id).

## 6. API surface (REST, JSON, `/v1`)

Auth and keys
- `POST /auth/telegram` verify Telegram Login payload; `POST /auth/otp/request`, `POST /auth/otp/verify`
- `POST /auth/code/register`, `POST /auth/code/login` (code-only accounts)
- `POST /auth/refresh`, `POST /auth/logout`, `DELETE /me` (delete account and all data)
- `GET/PUT /me/keybag`; `GET/POST /me/consents`; `PATCH /me` (language, pseudonym)
- Admin: `POST /admin/auth/login`, `POST /admin/auth/totp`

Detection (AI)
- `GET /models/stage1/manifest`, `GET /models/stage1/latest` (signed artifact)
- `POST /detect` anonymous text -> Stage 1 server-side result (same model as client)
- `POST /detect/deep` consented Stage 2 (redaction preview via `POST /detect/redact-preview`)
- `POST /detect/screenshot` OCR fallback (explicit consent flag required)
- `POST /detect/pileon`, `POST /ai/extract`, `POST /ai/summarize-safe`
- `POST /feedback`

Vault
- `GET/POST /cases`, `GET/PATCH/DELETE /cases/{id}`
- `POST /cases/{id}/items` (client-encrypted), `GET /cases/{id}/items`, `DELETE /items/{id}`
- `GET /items/{id}/blob` (ciphertext), `GET /cases/{id}/chain` (chain and receipts)
- `POST /cases/{id}/manifest`, `POST /packs/render`, `GET /verify/{code}`, `POST /verify`
- `POST /ingest` (share-in path for signed-in users; transient classify then seal to her public key)

Photo, Code Red, Stalking
- `POST /photo/hashes`, `GET /photo/hashes`, `DELETE /photo/hashes/{id}`, `POST /photo/check` (hash in, not image)
- `GET /codered/steps?lang=`, `POST /codered/takedown-pack` (platform list, case refs -> text pack)
- `GET /stalking/questions?lang=`, `POST /stalking/evaluate` (answers -> ranked actions; stateless)

Assistant, circle, danger
- `POST /assistant/chat` (stateless by default), `POST /danger/assess`
- `GET/POST/DELETE /circle/contacts`, `POST /circle/alert`, `POST /circle/takeover/grant|revoke`

Advocate pipeline
- `POST /share` (create shared case), `GET /share`, `POST /share/{id}/withdraw`, `GET/POST /share/{id}/thread`
- Admin: `GET /admin/inbox`, `GET /admin/cases/{id}`, `PATCH /admin/cases/{id}/status`, `POST /admin/cases/{id}/notes`,
  `GET /admin/referrals`, `POST /admin/cases/{id}/refer`, `GET /admin/audit`
- Admin AI (subscription gated): `POST /admin/ai/triage|summarize|actions|draft-report|translate`
- `GET /admin/verification/queue`, `POST /admin/verification/{id}/decision`

Insights, channels, plans
- `POST/DELETE /cases/{id}/insights` (opt-in requires a shared case and fixed-choice dimensions)
- `GET /insights/orgs/{org_id}/overview|trends|funnel` (org-scoped, k-anonymous)
- `POST /channels/ussd` accepts `sessionId`, a 64-hex `phoneHash`, and numeric `text` path;
  returns aggregator `CON`/`END` text. Redis stores only language, under an HMAC-derived key,
  for `USSD_SESSION_TTL_S` (180 seconds by default).
- `POST /channels/ussd/simulator` is a synthetic demo endpoint (Amharic by default);
  `POST /channels/sms` accepts fixed guidance keywords only;
  `GET /content/guidance?lang=&topic=&region=` returns template text and audio IDs. Audio is
  not bundled (`audio_available: false`); regional referral availability and verification are
  exposed rather than inferred.
- `GET/PUT /superadmin/orgs`, `/superadmin/subscriptions`, `GET /plans`
- `POST /telegram/webhook/{secret}`; `GET /healthz`, `GET /readyz`

Conventions: problem+json errors with stable `code`; `Accept-Language`/`lang` param; idempotency key header
on POSTs that create; pagination `limit`/`cursor`; no content in query strings.

## 7. Background jobs (arq)

OCR fallback, Stage 2 calls (with timeout), PDF render, alert delivery (Telegram/SMS), takedown follow-up
reminders (metadata only), data retention sweeps (ID images, alerts, expired sessions), insight aggregation,
model registry checks, KB re-embedding. Job payloads contain ids only, never content. Plaintext needed by
a job is passed through an in-memory path, never Redis.

## 8. Configuration (`.env.example`)

`APP_ENV, SECRET_KEY, HMAC_PEPPER, RATE_LIMIT_SALT_ROTATION, DATABASE_URL, REDIS_URL, S3_ENDPOINT, S3_BUCKET,
S3_ID_BUCKET, SERVER_SIGNING_KEY_PATH, JWT_ISSUER, TELEGRAM_BOT_TOKEN, TELEGRAM_WEBHOOK_SECRET,
SMS_PROVIDER, SMS_API_KEY, LLM_PROVIDER, LLM_API_KEY, LLM_MODEL_FAST, LLM_MODEL_SMART, LLM_TIMEOUT_S,
LLM_ENABLED, EMBEDDINGS_MODEL, OCR_ENABLED, K_ANON_MIN, USSD_SESSION_TTL_S, ID_IMAGE_TTL_HOURS,
ALERT_TTL_DAYS, LOG_LEVEL`. Defaults for `LLM_MODEL_*`: check the provider's current model names;
keep them as env values.
Dev uses fake providers: `LLM_PROVIDER=fake`, `SMS_PROVIDER=console`. `K_ANON_MIN` defaults to 10.

## 9. Privacy by code (mechanisms, not promises)

- **Log scrubber**: structlog processor drops/hashes any key in a deny-list and any value that matches
  phone/email/URL patterns; request/response body logging is disabled globally.
- **No IP storage**: rate-limit key = HMAC(ip + user-agent + daily salt); counters expire in minutes.
- **Canary test** (`tests/privacy/`): send unique canary strings through every flow, then scan logs, DB dump,
  Redis keys, S3 objects and job payloads. Any hit fails CI.
- **Transient plaintext**: functions that handle plaintext live in `*_transient.py` or are decorated with
  `@plaintext_scope`, which forbids passing the value to loggers, DB sessions and queues (checked in tests).
- **Least privilege DB roles**: app role cannot UPDATE/DELETE `audit_logs`; analytics role sees only
  `insight_events`.
- **Insight disclosure control**: event rows contain no user/case identifiers or text. Analytics RLS
  requires a transaction-local org id. Dashboards have fixed releases (no query filters); cells
  below `K_ANON_MIN` merge into `other` only when the merged cell reaches k, otherwise they are
  suppressed. Every released count is rounded down to a k-sized bucket, preventing exact small
  residuals through differences between fixed releases. The funnel is suppressed as a whole if any
  stage is below k. Opting out stops future contributions; an already-written anonymous event cannot
  be retracted because it is intentionally unlinkable.
- **USSD/SMS**: callback contracts reject free-form text except numeric USSD paths and fixed SMS
  keywords. Session values contain only the selected locale, with a short TTL; session and phone
  hashes are HMACed together for the Redis key. Privacy tests scan responses, logs, and Redis
  snapshots for canary content and raw-phone markers.
- **Synthetic insight data**: `python -m scripts.seed_insights --org-id <uuid> [--count N]` is
  disabled in prod; seeded events carry `synthetic=true`, surfaced in overview/trend response labels.
- **Retention sweeps** are tested with frozen time.
- **Admin visibility**: admins decrypt in their browser; every ID-image view is an audit record.

## 10. Testing strategy

Unit tests for crypto, chain, normalization, rules, fusion, k-anonymity, Ethiopian calendar; property-based
tests (hypothesis) for chain tamper detection and sealed-box round trips; integration tests per router
with a real Postgres/Redis/MinIO in Compose; AI tests with the fake LLM and recorded fixtures plus the
benchmark harness; prompt-injection and red-team suites; end-to-end demo script (SRS section 12); privacy
canary test; load smoke test for the latency targets (NFR-PRF).

`scripts/seed.py` creates idempotent fictional demo accounts, an organization, encrypted sample cases,
synthetic insight events, a test-split benchmark subset, and KB rows. `scripts/demo_e2e.py` runs the
13-step SRS demo using HTTP requests against a local app backed by the configured service stack;
`tests/e2e` runs the same scenario in CI. The runner explicitly removes the demo survivor account only
after verifying that `/auth/panic` revoked its session.

## 11. Deployment

Docker Compose profiles `dev` and `prod`; one image for API and worker; migrations on release; health and
readiness endpoints; production profile sets `APP_ENV=prod`, rejects placeholder application secrets,
and mounts the signing key as a Docker secret; HTTPS terminated at the proxy; HSTS and security headers;
separate buckets for evidence and ID images (TTL lifecycle on the ID bucket).

## 12. Refinements to the SRS (update the SRS when approved)

1. FR-EVD-3: bot-ingested items are sealed to her **public key** on arrival; no server-held per-user key.
2. FR-EVD-2/8: add **server-signed receipts** (existence-at-time proof) to the hash chain and verification.
3. FR-EVD-7: PDF rendering is client-side or an in-memory server render of client-supplied plaintext.
4. FR-SUB: sharing re-seals to each org member's key (multi-recipient); late joiners need explicit re-wrap.
5. FR-DET-8: Stage 1 model is distributed as a **signed artifact** with version and hash.
6. Stage 2 returns **reason codes**; localized templates produce the explanation (no free-text rationale to users).
7. New: case-level **risk score** with explainable factors (AI_SPEC section 9).
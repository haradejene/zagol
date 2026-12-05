# BUILD_PROMPTS: build the Zagol backend step by step with Claude Code

## How to use this file

1. Create a repo (for example `zagol-backend`). Put these files in it:
   `CLAUDE.md` (root), `docs/SRS.md`, `docs/ARCHITECTURE.md`, `docs/AI_SPEC.md`, `docs/BUILD_PROMPTS.md`.
2. Open the repo in VS Code and start Claude Code in the terminal. Switch to **plan mode** (Shift+Tab until
   plan mode shows) for Prompt 0, read the plan, correct it, then approve.
3. Paste **one prompt per session**, in order. Each is one vertical slice with acceptance criteria.
4. After each slice: run `make lint test canary`, read the diff, commit, check that `docs/PROGRESS.md` is
   updated, then `/clear` before the next prompt (the prompt re-reads what it needs).
5. If a slice is too big, tell Claude to split it. If it wants to deviate from the docs, require a written
   plan in `docs/plan/` first.
6. You stay responsible for: reviewing crypto and auth code, native-speaker review of every Amharic,
   Afaan Oromoo and Tigrinya string, verifying hotline numbers, keeping API keys out of the repo, and using
   synthetic data only.

Conventions used below: "Read" lists the doc sections to open (do not paste whole docs). "Done when" is the
acceptance test. Every prompt implicitly includes: follow `CLAUDE.md` hard rules, add tests, keep
`make lint test canary` green, update `docs/PROGRESS.md`.

---

## Prompt 0: Plan (use plan mode, write no code)

```text
Read CLAUDE.md, docs/ARCHITECTURE.md, docs/AI_SPEC.md and these SRS parts: sections 1.4, 3, 4 (all FR),
7, 9 and 12. Do not write code.

Produce docs/plan/000-backend-plan.md containing:
1. A restatement of the backend scope in your own words (max 15 lines).
2. The module dependency order and the slice order you propose (compare with docs/BUILD_PROMPTS.md).
3. Any conflicts, gaps or risks you see between the SRS, ARCHITECTURE and AI_SPEC. Be specific.
4. Decisions you need from me (list with a recommended default for each).
5. Library choices you would change and why (default: keep ARCHITECTURE section 1).
6. A test strategy per slice and how the privacy canary test will work.
Stop and wait for my approval. Do not start implementing.
```

**Done when:** the plan exists, open questions are answered, and `docs/PROGRESS.md` is created with the slice list.

---

## Prompt 1: Scaffold and dev environment

```text
Read: docs/ARCHITECTURE.md sections 1, 3, 8, 11. Create the project skeleton.

Do:
- pyproject.toml (uv), pinned dependencies for the stack in ARCHITECTURE section 1, dev tools
  (pytest, hypothesis, httpx, freezegun, ruff, mypy, bandit, pip-audit, pre-commit).
- Directory tree exactly as ARCHITECTURE section 3 (empty packages with __init__.py and short docstrings).
- Dockerfile (python 3.12-slim, tesseract with amh/tir/eng, fonts-noto-core, libpango for WeasyPrint)
  and docker-compose.yml with api, worker, postgres+pgvector, redis, minio (profiles dev/prod).
- Makefile with: up, down, migrate, seed, test, lint, eval, canary, openapi, fmt.
- .env.example from ARCHITECTURE section 8 (fake providers by default), .gitignore (never commit .env),
  pre-commit config, GitHub Actions workflow running lint, mypy, tests, pip-audit, bandit.
- GET /healthz and GET /readyz (db, redis, storage checks) and a first test.

Done when: `make up` starts everything, `/healthz` returns 200, `make lint test` pass in CI.
```

---

## Prompt 2: Core platform (settings, logging scrubber, security, errors, i18n, calendar)

```text
Read: CLAUDE.md hard rules 2 and 8; ARCHITECTURE sections 2, 9.

Implement app/core:
- settings.py with pydantic-settings; fail fast on missing secrets in prod.
- scrubber.py + logging.py: structlog JSON logs; a processor that drops/hashes denylisted keys
  (body, text, message, content, prompt, phone, email, filename, ip, token) and any value matching phone,
  email or URL patterns. Disable request/response body logging everywhere.
- security.py: security headers, CORS allowlist, request size limits, request-id, trusted proxy handling.
- ratelimit.py: Redis sliding-window limiter; key = HMAC(ip + user-agent + daily salt); never store raw IP.
- errors.py: RFC 7807 problem+json with stable `code` values; no stack traces to clients.
- i18n.py: locale negotiation (am, om, en, ti), template loader from data/templates with English fallback
  and a `template_missing` metric (no content).
- ethiopian_calendar.py: Gregorian <-> Ethiopian conversion with tests (include the known pair
  2026-09-11 = 1 Meskerem 2019 and leap-year cases; verify against an authoritative converter and
  tell me what you used).
- ids.py (uuid), time.py (UTC helpers).

Done when: tests prove the scrubber removes planted phone/email/URL strings from log output, rate limiting
works, errors are problem+json, calendar conversions pass table-driven tests.
```

---

## Prompt 3: Database models and migrations

```text
Read: ARCHITECTURE section 4 (schema), section 9 (least-privilege roles), SRS section 8 (data, retention).

Implement app/db: SQLAlchemy 2 async models for every table in ARCHITECTURE section 4, Alembic migrations,
indexes, constraints and cascades. Create DB roles in a migration or init script: `app` (no UPDATE/DELETE
on audit_logs), `analytics` (SELECT on insight_events only). Add pgvector extension and kb_chunks.
Add a `scripts/seed.py` skeleton (empty for now) and a retention sweep module signature
(workers/retention.py) without implementation.

Done when: `make migrate` works up and down on an empty DB, a test proves audit_logs cannot be updated or
deleted by the app role, cascade deletion of a user removes all user-owned rows (test with a fixture).
```

---

## Prompt 4: Auth, trust tiers, consent, key bags

```text
Read: SRS 4.3 (FR-REG, FR-AUTH), ARCHITECTURE sections 4-6 (auth, key_bags), CLAUDE.md rules 1, 2, 9.

Implement app/auth:
- Telegram Login verification (HMAC check of the payload, auth_date freshness).
- Phone OTP with a provider interface; console provider for dev; rate limits and attempt limits;
  store only HMAC of the phone (optional encrypted copy).
- Code-only accounts: client sends a derived secret; server stores argon2id hash; no phone/email.
- Sessions: short-lived access JWT + rotating refresh tokens (hashed), device labels, revoke, logout all.
- RBAC dependencies: anonymous, user (tier 1), verified (tier 2), trusted_contact, org advocate,
  org manager, super admin; organization scoping helper. Admin accounts need TOTP.
- Consents: record, revoke, check helper `require_consent(purpose)`.
- Key bag endpoints: GET/PUT /me/keybag (public key, wrapped private key, KDF params, recovery wrap).
- DELETE /me: delete account and all data (cascade, object storage blobs, telegram link).
- Tier rules: vault, photo, codered, assistant, circle, share never require tier 2 (FR-REG-4).

Done when: tests cover each login path, replayed Telegram payloads fail, OTP brute force is blocked,
refresh rotation prevents reuse, tier gates behave, deleting an account leaves no rows or blobs (use the
privacy test helper), and no log line contains a phone number or token.
```

---

## Prompt 5: AI foundation (normalization, language ID, rules engine, lexicon)

```text
Read: docs/AI_SPEC.md sections 2, 3, 4 completely. Read CLAUDE.md rule 6 and the language rules.

Implement app/ai/normalize.py, langid.py, reasons.py, lexicon.py, rules.py exactly as specified.
Create data/lexicon/ skeletons for eng, amh, amh_latn, orm, tir and data/lexicon/variants/amh_latn.yaml.
Write only English entries as real rules. For local languages create the file structure plus a review CSV
generator (scripts/export_lexicon_review.py). Do NOT invent local-language phrases; mark every local entry
needs_native_review. Ship language-independent rules: payment tokens (telebirr, birr, CBE Birr, ብር),
amounts, Ethiopian phone numbers, URLs.

Done when: golden fixtures for each script pass; normalization is idempotent (hypothesis); homophone folding
is tested against the Unicode Ethiopic chart code points; the rule combination logic in AI_SPEC section 4
has table-driven tests; a rule hit returns correct character spans mapped back to the original text.
```

---

## Prompt 6: Stage-1 classifier (train, calibrate, export, serve)

```text
Read: docs/AI_SPEC.md sections 5, 12, 13 (metrics only). Read ARCHITECTURE section 6 (models endpoints).

Implement:
- scripts/generate_synthetic.py: scenario-matrix generator that creates DRAFT synthetic data plus a review
  CSV for native reviewers. It must work with the fake LLM provider offline (template-based fallback) so we
  can bootstrap. All data is labelled synthetic. Never use real messages.
- scripts/train_stage1.py: char n-gram TF-IDF + one-vs-rest logistic regression, class weights, per-class
  Platt calibration, split by scenario family; writes a metrics report.
- scripts/export_stage1.py: vocab/idf/int8 coef/intercept/calibration JSON, manifest.json, Ed25519
  manifest.sig, golden_vectors.json. Target < 1.5 MB gzipped.
- app/ai/stage1.py: Python reference inference identical to the documented JS algorithm.
- GET /v1/models/stage1/manifest and /latest; POST /v1/detect (anonymous, rules + stage1 only, no storage).

Done when: golden vectors reproduce within 1e-3; export size target met; signature verifies; /v1/detect
returns a DetectResult with confidence and abstain; no content in logs; a small bootstrap benchmark report
is generated (and clearly labelled draft/synthetic).
```

---

## Prompt 7: Redaction, LLM client, Stage 2, fusion, templates, deep detect

```text
Read: docs/AI_SPEC.md sections 6, 7, 8, 9 completely. Read CLAUDE.md rules 5, 6, 7.

Implement:
- app/ai/redaction.py with reversible in-memory mapping and POST /v1/detect/redact-preview.
- app/ai/llm.py: LLMClient interface, AnthropicClient (default), FakeClient with fixtures; env-driven model
  names; temperature 0; timeouts; one schema retry; circuit breaker; kill switch LLM_ENABLED.
- app/ai/prompts/detect_v1.md exactly from the spec; app/ai/schemas.py (Pydantic strict);
  app/ai/stage2.py with validation, span clipping and unknown-code dropping.
- app/ai/fusion.py per section 8 (weights, max severity, needs_care, abstain, confidence rules).
- app/ai/templates.py + data/templates/{en,am,om,ti}: explanations keyed by reason code, guidance keyed by
  category and severity, disclaimer, helplines. Fill English fully; local languages as reviewed-needed skeletons
  with English fallback. Crisis text comes only from templates.
- POST /v1/detect/deep (requires explicit consent flag; stage 2 with redaction; fallback to stage 1 on any
  failure with `degraded: true`).

Done when: tests prove (a) no raw phone/email/URL reaches the fake LLM payload, (b) injection strings do not
change output, (c) timeouts and bad JSON fall back to Stage 1, (d) fusion tables behave, (e) the response
explanation is built from templates only, (f) the LRU cache never persists content.
```

---

## Prompt 8: OCR and screenshot flow

```text
Read: SRS FR-DET-10; AI_SPEC sections 1, 7 (image handling).

Implement POST /v1/detect/screenshot (server OCR fallback, requires explicit `consent_send_image=true`):
tesseract (amh+tir+eng), image validation (type, size, dimensions), EXIF stripping, in-memory only processing,
then the same pipeline as /detect/deep. Images are never written to disk or object storage; use temp memory
buffers and verify with a test. Return the extracted text so she can confirm it before analysis.

Done when: OCR works on synthetic images rendered with Noto fonts for Amharic, Tigrinya and English (generate
them in tests); invalid files are rejected; a canary test proves no image bytes or OCR text persist anywhere.
```

---

## Prompt 9: AI extras (extractor, pile-on, case risk, danger)

```text
Read: docs/AI_SPEC.md sections 10, 11, 14, 17.

Implement app/ai/extract.py (+ POST /v1/ai/extract, consented), pileon.py (SimHash clustering and ranking,
+ POST /v1/detect/pileon, 500 comment cap, nothing stored), risk.py (deterministic explainable case risk
score), danger.py (rules + stage-2 flags -> none|concern|urgent, + POST /v1/danger/assess).
Add POST /v1/ai/summarize-safe (neutral, non-graphic summary for "read it for me", redacted, consented).

Done when: table-driven tests cover risk factors and bands; pile-on clusters near-duplicates and ranks threats
first; danger urgent cases return the Danger Protocol template without any LLM call; extractor output is
marked as a suggestion; no content persists (canary).
```

---

## Prompt 10: Vault core (cases, sealed items, hash chain, receipts)

```text
Read: ARCHITECTURE section 5 (all), SRS 4.7 (FR-EVD), CLAUDE.md rules 2, 3.

Implement app/vault:
- crypto.py with libsodium (PyNaCl): sealed box helpers, Ed25519 signing, constant-time compare. No custom
  crypto. AAD binds ciphertext to (case_id, seq, user_id).
- chain.py: chain_hash_n = SHA-256(chain_hash_{n-1} || item_hash || captured_at), genesis per case.
- receipts.py: server-signed receipts over (case_id, seq, chain_hash, received_at).
- Cases and items routes from ARCHITECTURE section 6: client uploads ciphertext + metadata; server validates
  sequence and signs a receipt; blob goes to object storage; GET /items/{id}/blob returns ciphertext only;
  GET /cases/{id}/chain returns chain + receipts; delete item/case with cascades and blob removal.
- A python client helper in tests/helpers/ that plays the browser role (generates keys, encrypts, seals).

Done when: round-trip tests pass; hypothesis tests prove that altering, reordering or removing any item
breaks chain verification at the right seq; the DB and object store contain no plaintext (canary); receipts
verify; deleting a case removes ciphertext blobs.
```

---

## Prompt 11: Packs and verification (court-ready PDF)

```text
Read: ARCHITECTURE section 5 (pack and verification), SRS FR-EVD-7, FR-EVD-8, NFR-LOC-2.

Implement:
- POST /v1/cases/{id}/manifest: signed manifest (items metadata, hashes, chain, receipts, risk summary).
- POST /v1/packs/render: accepts client-supplied plaintext items + manifest, renders a PDF IN MEMORY with
  WeasyPrint and Noto Sans Ethiopic. Contents: cover, item list, timestamps (Gregorian and Ethiopian
  calendar), hashes, chain check, AI severity summary labelled as a suggestion, timeline, reporting-options
  page (from templates, marked TODO verify), disclaimer, verification code and QR. No persistence.
- verification_code scheme from ARCHITECTURE; GET /v1/verify/{code} and POST /v1/verify (manifest upload)
  returning chain_valid, receipts_valid, signer key id, time, and the first broken seq if any.

Done when: rendering works with Amharic text; the verify endpoint detects a tampered manifest and a
removed item; the PDF text layer contains Ge'ez correctly (test via text extraction); nothing is written to
disk (assert tmp dir unchanged); a PDF opens in a viewer (include a sample artifact in the test output).
```

---

## Prompt 12: Telegram bot and ingest

```text
Read: SRS 4.6 (FR-TG), ARCHITECTURE section 5 (Telegram path), CLAUDE.md rules 3, 4.

Implement app/telegram with aiogram 3 webhook (POST /v1/telegram/webhook/{secret}, secret token header
verified):
- /start with one-time link code flow (FR-TG-1); /unlink; /delete_all; language selection.
- Forward flow: classify (Stage 1 + rules; Stage 2 only if she enabled it), reply with severity and
  localized guidance, then seal the item to her PUBLIC key and store ciphertext; discard plaintext.
  Server computes item_hash and extends the chain with a receipt.
- Group protection: bot as admin; default "flag and notify admins, review before delete"; save a sealed
  copy before any deletion; configurable sensitivity; every action logged without content.
- Notice that Telegram is not end-to-end encrypted for bots (FR-TG-9).
- POST /v1/ingest for the app's share-in path with the same transient-then-seal behaviour.
- Circle alerts via the bot are added in Prompt 15; leave an interface.

Done when: tests with recorded Telegram update fixtures cover linking, forward flow, group flagging and unlink;
the canary test proves no plaintext in DB, logs, Redis or jobs; webhook rejects bad secrets.
```

---

## Prompt 13: Photo Shield, Code Red, Stalking Check-up

```text
Read: SRS 4.8, 4.9; AI_SPEC section 18; CLAUDE.md rule 10.

Implement:
- app/photo: POST/GET/DELETE /photo/hashes (client sends a perceptual hash, never an image), POST /photo/check
  (hash similarity with Hamming distance threshold, returns score), group blocklist opt-in tables for the bot
  (FR-TG-8, FR-HSH-9), honest-limits copy via templates, StopNCII/Take It Down link-out guidance, and a hard
  refusal path for minors (guidance only).
- Code Red: GET /codered/steps?lang=, POST /codered/takedown-pack building platform-specific text from
  templates (TikTok, Facebook, Instagram, Telegram, YouTube) with `last_verified`/TODO verify fields; nothing
  is sent automatically; takedown_logs tracking with follow-up reminder metadata.
- app/stalking: questions (<= 12) and a deterministic evaluator that returns ranked actions plus the "safe
  order" warning; stateless; no device scanning.

Done when: hash checks match near-duplicates in tests (use bit-flipped synthetic hashes); no image bytes are
accepted by any photo endpoint (assert); takedown packs render per platform and language with fallbacks;
stalking evaluation is table-tested; all strings come from templates.
```

---

## Prompt 14: Assistant with retrieval (RAG)

```text
Read: docs/AI_SPEC.md section 15 and 19 (assistant suite). Read SRS 4.10.

Implement app/ai/assistant: KB ingestion script (data/kb/*.md front matter -> chunks -> local multilingual
embeddings -> pgvector), retrieval with similarity threshold, the system prompt from the spec, JSON output
with citations and dates, stateless chat (client sends recent turns), danger pre-check that bypasses the LLM
for urgent cases, and POST /v1/assistant/chat.
Author an initial English KB (placeholders clearly marked TODO verify for contacts and legal points):
platform safety settings, evidence capture, sextortion response, StopNCII/Take It Down, reporting per
platform, digital hygiene, helpline list from CLAUDE.md.

Done when: the assistant red-team suite passes (no blaming, never advises paying, no hacking/doxxing help,
admits unknowns, points to helplines, shows citations); urgent danger returns the template instantly; no chat
content persists; answers cite KB ids.
```

---

## Prompt 15: Trusted Circle, alerts, Danger Protocol

```text
Read: SRS 4.11 (FR-CIR), ARCHITECTURE section 4 (trusted_contacts, alerts).

Implement app/circle: invitation flow (contact must accept via Telegram bot or phone link), max 5 contacts,
POST /circle/alert (neutral text, no content, no location unless opted in), take-over grant/revoke with scoped
item selection (items re-sealed to the contact's key; contact sees only those), duress-PIN-triggered silent
alert endpoint, alert delivery workers (Telegram first, SMS provider interface), 30-day alert purge, and the
Danger Protocol endpoint wiring (uses danger.py). Telegram constraint: bots cannot message people who have not
started the bot; the invitation flow must account for it.

Done when: tests cover invite/accept/revoke, alert delivery with the fake provider, no-content guarantee in
payloads and logs, take-over scope enforcement (a contact cannot read unselected items), purge job with
frozen time.
```

---

## Prompt 16: Advocate pipeline, admin API, audit, subscriptions, admin AI

```text
Read: SRS 4.12, 4.16; ARCHITECTURE section 5 (sharing), section 6 (admin API); AI_SPEC section 16.

Implement app/advocate:
- Organizations, members, per-member public keys; POST /share (client re-seals items to each recipient member,
  chooses anonymous or identified; server stores shared_payloads, case_code, owner_ref HMAC), status updates,
  withdraw (removes shared payloads), secure thread (case_messages encrypted to recipients) incl. anonymous
  case-code mode.
- Admin API: inbox with filters, case view, status, notes, referral directory (seeded from a reviewed file,
  TODO verify), refer-case action (requires her consent flag), audit endpoint.
- audit.py: every sensitive read, export, status change, decision writes an append-only audit record (no content).
- Subscriptions: plans free/pro/insights/enterprise, super admin activate/suspend/extend, `ai_gate` dependency.
- Admin AI endpoints (pro+ only): triage, summarize, actions (fixed catalogue), draft-report, translate. Input
  is transient decrypted text from the advocate's browser, redacted unless identified; outputs labeled suggestion.

Done when: an advocate cannot read cases not shared with their org; anonymous cases never reveal identity in
any admin response (test every field); withdrawn cases disappear; AI endpoints return 402/403 without
subscription; audit rows exist for each sensitive action; admin 2FA is enforced.
```

---

## Prompt 17: Tier 2 verification (simulated first)

```text
Read: SRS 4.3 (FR-REG-5..11), FR-ADM-1, FR-ADM-2, NFR-SEC-3.

Implement routes: (a) partner-issued one-time QR token (org member creates; user redeems), (b) vouching by two
verified members, (c) ID + liveness behind a `VerificationProvider` interface with a SimulatedProvider for
demos (no real IDs; reads a synthetic test ID fixture). ID images go only to the isolated bucket with TTL;
default deletion at decision (max 7 days); admin review queue with ephemeral signed URLs, no download, every
view audited. Gender is never inferred from a face. Approved users become tier 2.

Done when: tier changes only via approved routes; images are deleted at decision (frozen-time test);
SimulatedProvider is the only provider enabled by default and the code states clearly it is simulated;
audit rows exist for every image view.
```

---

## Prompt 18: Impunity Map (insights)

```text
Read: SRS 4.13 (FR-INS); ARCHITECTURE section 4 (insight_events); CLAUDE.md rule 2.

Implement app/insights: opt-in per case writes an InsightEvent (abuse type, severity, platform, coarse
region, week, language; no ids, no text); aggregation queries with k-anonymity (K_ANON_MIN, default 10),
suppression and merging of small cells, funnel (reported -> referred -> resolved) from shared case status,
org-scoped overview/trends/funnel endpoints, analytics DB role, and a synthetic seed generator labelled
synthetic. Optional: Laplace noise flag (off by default).

Done when: tests prove cells below k are never returned (including via differencing across filters: define and
test your mitigation), insight events contain no identifiers, orgs only see their own data, seed data is
labelled synthetic in every response.
```

---

## Prompt 19: Channels (USSD, SMS, content service)

```text
Read: SRS 4.15 (FR-CHN-3..5), ARCHITECTURE section 6 (channels).

Implement app/channels: POST /channels/ussd (generic aggregator callback contract: sessionId, phone hash,
text path; returns CON/END responses), a menu tree from data/templates/ussd/{en,am,om,ti}.yaml (safety guide,
what to do now, nearest services by region, helplines, language switch), SMS keyword handler (guidance only,
never requests abuse content), content service GET /content/guidance?lang=&topic= (templates + audio ids),
and a USSD simulator page/endpoint for demos. Session state in Redis with short TTL; no personal content typed
or stored; phone numbers only as HMAC.

Done when: menu navigation tests pass per language; session expiry works; no content or raw phone in logs/Redis
dumps (canary); the simulator reproduces the demo flow in Amharic (skeleton text flagged for native review).
```

---

## Prompt 20: Evaluation harness, benchmark, CI gates

```text
Read: docs/AI_SPEC.md sections 12, 13, 19, 20.

Implement app/ai/eval and `make eval`: loads data/benchmark/benchmark.jsonl, runs rules, stage1, fusion and
(optionally, with fake or live provider) stage 2, and writes reports/eval/<date>.{md,json} with per-category x
language x script precision/recall/F1, critical recall and precision, hard-negative false-alarm rate, ECE,
abstain rate, latency p50/p95 and a cost estimate. Print model, lexicon, template, prompt and dataset
versions in the header. Add baseline comparison and the CI gates from section 13. Add the dataset card.
Wire the injection, assistant and privacy suites into `make eval` and CI.

Done when: `make eval` produces a readable report on the bootstrap synthetic set; CI fails when a gate is
violated (demonstrate with a deliberately degraded fixture); the report states clearly that the dataset is
synthetic and not yet native-reviewed unless reviewer approvals are recorded.
```

---

## Prompt 21: Security and privacy hardening

```text
Read: CLAUDE.md hard rules; ARCHITECTURE sections 9, 10; SRS 7.1, 7.2, 7.7.

Do a hardening pass:
- tests/privacy/test_canary.py: send unique canary strings through EVERY content-handling endpoint and flow
  (detect, deep, screenshot, ingest, telegram, vault, share, thread, assistant, pileon, extract), then scan
  application logs, DB dump, Redis keys/values, object storage, job payloads and error responses. Any hit
  fails.
- Threat-model tests from SRS 7.7 (e.g., admin cannot read unshared case, anonymous share leaks nothing,
  bot cannot delete without a log, hash-shield match is hidden pending review).
- Security: headers audit, CSRF/XSS/SQL injection/SSRF checks, upload fuzzing, JWT misuse tests, rate-limit
  and lockout tests, dependency audit, secrets scan, bandit clean. Argon2/KDF parameters documented.
- Retention sweeps verified with frozen time (ID images, alerts, sessions).
- Performance smoke: latency targets from NFR-PRF for detect, bot reply, pack render; report results.
- Write docs/SECURITY.md: what the server can and cannot see, known limits (Telegram, SMS, LLM vendor),
  incident response outline.

Done when: `make canary` and all security tests pass; docs/SECURITY.md exists and matches reality.
```

---

## Prompt 22: Demo seed, end-to-end, OpenAPI, release

```text
Read: SRS section 12 (demo scenario), ARCHITECTURE section 11.

Implement scripts/seed.py (synthetic personas, orgs, advocate accounts, sample cases, benchmark subset,
KB), scripts/demo_e2e.py that executes SRS section 12 steps 1-13 against a running stack using the python
client helper (offline detection parity check, deep detect with redaction, share-in, bot forward with
recorded updates, tamper test, pack and verification code, Code Red, photo hash and near-duplicate check, circle
alert, anonymous share and thread, admin triage, impunity map, USSD simulator, benchmark table, panic wipe =
account/session cleanup), and tests/e2e running the same in CI. Export docs/openapi.json, write README.md
(quickstart, env vars, architecture diagram in mermaid, security notes) and a prod compose profile.

Done when: `make seed && python scripts/demo_e2e.py` prints a green checklist for every demo step; OpenAPI is
exported; README quickstart works from a clean clone.
```

---

## Prompt R: Fresh-eyes review (run any time, ideally after prompts 10, 16 and 21)

```text
Act as an independent security and privacy reviewer. Do not change code. Read CLAUDE.md hard rules, then
review the last N commits (or the module I name). Look for: plaintext handling that could reach disk, logs,
queues or caches; places where content could enter a log field; missing authorization or org scoping;
anonymous-share identity leaks; crypto misuse (nonce reuse, missing AAD, key handling); LLM calls without
redaction; prompts that treat user text as instructions; templates replaced by free-form model text in crisis
flows; missing consent checks; weak tests. Output docs/reviews/YYYY-MM-DD-<topic>.md with findings ranked by
severity, evidence (file and line), and a fix plan. Wait for my decision before changing anything.
```

## Prompt Z: Resume after a break or /clear

```text
Read CLAUDE.md and docs/PROGRESS.md. Summarize in 10 lines where we are, what the next slice is according to
docs/BUILD_PROMPTS.md, and any blocked items. Then run `make lint test canary` and report the result.
Do not start coding until I confirm the next slice.
```

## Handy add-on prompts

- **Split a slice:** "This slice is too large. Propose a split into 2-3 smaller slices with acceptance criteria and wait."
- **Native review package:** "Export all `needs_native_review` strings, lexicon entries and templates into
  `reports/native_review/<lang>.csv` with context and gloss columns for reviewers."
- **Frontend contract:** "Generate `docs/FRONTEND_CONTRACT.md` from the OpenAPI file: auth flow, key-bag and
  sealing steps for the browser, Stage-1 model loading and parity test, share target handling, error codes."
- **Cost report:** "Run the eval harness with the live provider on 100 items and report Stage-2 cost per 1,000
  checks and p95 latency. Do not log content."
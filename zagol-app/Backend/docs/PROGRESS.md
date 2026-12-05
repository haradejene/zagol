# PROGRESS: Zagol backend

Update this file at the end of every slice. Plan: `docs/plan/000-backend-plan.md`.

## Status

- **Current:** S20 security/privacy hardening is implemented and local checks pass; integration canary and service-backed auth tests are pending a responsive Docker engine, 2026-12-05.
- **Also done:** S5 vault core (migration `0003`), S6 packs + verification (migration `0009`), S19 Tier 2 verification (migration `0010`), S9, S10, S11, S12, S13, S14, S17, BP 9 AI add-ons.
- **Next:** Complete S20 service-backed validation and S21 service-backed demo E2E validation.
- **Blocked:** Docker CLI does not currently receive a response from the Docker engine; `docker compose up --wait` and `docker info` timed out.
- **S16 note:** Amharic, Afaan Oromoo, and Tigrinya templates are provisional and flagged for native review; referral contacts remain unverified until partner confirmation.

## Decisions (approved with plan 000, 2026-12-04; all defaults accepted)

| # | Decision | Choice |
|---|---|---|
| 1 | Scope | Release 1 only (SRS 9.1); deferrals listed below |
| 2 | API prefix | `/api/v1` |
| 3 | Sessions | Opaque tokens in httpOnly, Secure, SameSite=Lax cookies + CSRF double-submit; no JWT |
| 4 | Pack PDF | Server renders in memory (WeasyPrint); text items by default, screenshots only if she opts in |
| 5 | Chain | Server computes `chain_hash` and assigns `seq`; AAD = (item_id, case_id, user_id) |
| 6 | Item hash | Salted: `SHA-256(salt‖canonical_envelope)`, salt inside the ciphertext |
| 7 | `/detect`, `/ingest` | Internal use (bot, USSD, explicit server fallback); PWA detects and encrypts on device |
| 8 | Screenshot fallback | Server Tesseract only in Release 1 |
| 9 | Stage-2 cache | Removed |
| 10 | Photo hash | dHash behind an `algo` field; PDQ later |
| 11 | Web push | Not in Release 1; Telegram for alerts and reminders |
| 12 | Frontend crypto | libsodium.js per `docs/CRYPTO_CONTRACT.md` (pending agreement from the frontend owner) |
| 13 | CI | `zagol-app/.github/workflows/backend.yml`, path filter `Backend/**` |
| 14 | Migrations | One per slice |
| 15 | Slice order | As below |

## Slices

| Slice | Content | BP prompt | Status |
|---|---|---|---|
| S0 | Backend plan | 0 | done |
| S1 | Scaffold, compose, Makefile, CI at repo root | 1 | done |
| S2 | Core platform + canary harness and scanner self-test | 2 | done |
| S3 | DB base: users, auth_identities, sessions, consents, key_bags, audit_logs, roles | 3 | done |
| S4 | Auth, tiers, consent, key bags (+ decoy, panic) + CRYPTO_CONTRACT.md | 4 | done |
| S5 | Vault core: cases, items, chain, receipts | 10 | done |
| S6 | Packs + verification | 11 | done |
| S7 | AI foundation: normalize, langid, rules, lexicon | 5 | done |
| S8 | Stage-1 train, export, serve | 6 | done |
| S9 | Redaction, LLM client, Stage 2, fusion, templates, deep detect | 7 | done |
| S10 | Telegram bot (link, forward, flag-only groups) | 12 | done |
| S11 | Photo Shield, Code Red, Stalking | 13 | done |
| S12 | Circle alerts, duress alert, Danger Protocol | 15 (+9 danger: `danger.py` done early) | done |
| S13 | Advocate pipeline, admin API, audit, subscriptions, admin AI, risk | 16 (+9 risk: `risk.py` done early) | done |
| S14 | Assistant with RAG | 14 | done |
| S15 | Impunity Map | 18 | done |
| S16 | Channels: USSD, SMS, content | 19 | done |
| S17 | Screenshot OCR fallback | 8 | done (real Tesseract amh/tir/eng tests pass in the Docker image) |
| S18 | Eval harness + CI gates | 20 | done |
| S19 | Tier 2 verification (simulated) | 17 | done |
| S20 | Security and privacy hardening | 21 | in progress (service-backed validation pending) |
| S21 | Demo seed, E2E, OpenAPI, README | 22 | in progress (implementation added; service-backed validation pending) |

**Deferred to Release 2:** group Hash-Shield, vouching, community (M14), web push.
(Take-over mode was pulled into Release 1 with S12 on 2026-12-04, as Prompt 15 asks for it.)
(Pile-on, extractor and summarize-safe were pulled into Release 1 on 2026-12-04 at the user's request.)

## Changes to apply when running each BUILD_PROMPT

These override `docs/BUILD_PROMPTS.md` where they conflict (see plan 000 §3).

- **S1:** CI goes in the repo root `.github/workflows/backend.yml`, not inside `Backend/`; pre-commit also goes at the repo root. Use `fastembed`, not `sentence-transformers`. Put scikit-learn and joblib in a `train` group. No JWT library.
- **S2:** Build the canary scanner, flow registry and scanner self-test now (`tests/privacy/`).
- **S3:** Core tables only. No FK cascade on `audit_logs`; add a `maintenance` role for the age-based purge.
- **S4:**
  - Cookie sessions + CSRF.
  - Decoy key bag; `POST /auth/panic` revokes sessions and deletes no data.
  - Write `docs/CRYPTO_CONTRACT.md`.
- **S5:**
  - The server is the sequencer.
  - Salted item hash; AAD uses item_id.
  - Add `sender_tag` (client HMAC) and `reason_codes` to `evidence_items`.
- **S6:** `packs` table with `pdf_sha256`.
- **S9:** No Stage-2 cache. Content work stays in-request, never in `arq`.
- **S12:** Duress alert response identical to a normal alert.
- **S13:** Store only `severity`, `risk_band`, `action_ids` and `triaged_at` on `shared_cases`. The consent preview mentions AI triage.
- **S21:** Panic revokes sessions only; the demo explicitly deletes its synthetic account afterward.

## Pending documentation updates

- [ ] SRS FR-EVD-3 and NFR-SEC-2: bot items are sealed to her public key; no server-held per-user key (plan C4).
- [ ] ARCHITECTURE:
  - `/api/v1` and cookie sessions;
  - `packs` table, `sender_tag`/`reason_codes`, decoy key bag;
  - no content in `arq` jobs (§7);
  - library changes (plan §5).
- [ ] AI_SPEC §7: remove the LRU cache. §11: LLM sees redacted text; placeholders are re-hydrated server-side.
- [ ] Hand the frontend mismatch list (plan G13) to the frontend owner.
- [x] Add `docs/SECURITY.md` covering visibility, retention, KDF parameters, third-party limits, and incident response.
- [ ] Run the durable-sink canary and integration auth/retention/JWT tests against the Docker stack.

## Log

- 2026-12-05: S20 security/privacy hardening implemented. The local unit/privacy suite passed
  (541 passed, 3 skipped); Ruff, mypy, Bandit, the local secret scan, and `pip-audit` passed.
  Performance smoke passed detect (153.04 ms), screenshot (127.78 ms), and Telegram forward
  (13.22 ms); PDF rendering was skipped because WeasyPrint/Pango is unavailable outside Docker.
  `docs/SECURITY.md` documents the current boundaries and limitations. Durable-sink canary and
  service-backed auth retention/JWT tests remain unverified because Docker commands did not return.
- 2026-12-05: S21 implementation started: deterministic synthetic personas and organization seed,
  encrypted demo case/keybags, synthetic InsightEvents, benchmark subset and KB ingestion; a 13-checkpoint
  HTTP demo is shared with `tests/e2e`. Added a production Compose environment with prod-mode validation
  and a signing-key secret mount, root quickstart/architecture/security README, and Makefile targets.
  Targeted Ruff/mypy, E2E test collection, OpenAPI export, and dev/prod Compose config validation pass.
  The linked Actions run's four test failures are fixed: use an owner connection for full erasure
  inspection, normalize NUL-separated PDF text extraction, and use an AsyncSession for ORM lookups.
  Explicit test settings also isolate unit tests from host LLM/S3 environment values. Local `uv run
  pytest` passes (582 passed, 51 skipped); Ruff and mypy pass. The service-backed integration tests
  and PDF rendering remain unverified locally because Docker is unresponsive and Pango is unavailable.
- 2026-12-05: S18 evaluation harness + CI gates (migration `0013`). `app.ai.eval` strictly loads
  synthetic JSONL and evaluates only the test split through rules, Stage 1 and fusion; Stage 2 is
  optional (off by default, fake/live selectable). Reports include per-category/language/script
  precision, recall, F1, hard-negative FAR, ECE, critical metrics, abstention, latency, cost and
  component versions. CI enforces the section 13 gates, compares the committed frozen-split
  baseline, runs injection/assistant/privacy suites, persists signed Stage-1 candidates in
  `model_registry` as inactive, and always uploads reports. Bootstrap data is labelled synthetic
  and not natively reviewed; initial baseline is the deterministic synthetic test split.
- 2026-12-05: S15 Impunity Map (migration `0011`): per-case opt-in writes an unlinkable, org-scoped
  `InsightEvent`; analytics role is read-only and RLS-scoped to one org. Overview/trends use k-threshold
  merging, fixed releases and k-sized rounded counts; funnel reads shared-case status and suppresses
  all stages if any is below k. `scripts.seed_insights` writes explicitly synthetic rows. Tests cover
  small-cell suppression, differencing/filter controls, event schema, and analytics-role org isolation.
- 2026-12-04: S0 plan approved; `docs/plan/000-backend-plan.md` and this file created.
- 2026-12-04: S1 scaffold. Notes for later slices:
  - Deps pinned exactly in `pyproject.toml` (uv.lock pins transitive). `redis` is 5.x because arq caps it.
  - **MinIO:** community images are no longer on Docker Hub/Quay; compose uses `cgr.dev/chainguard/minio` pinned by digest. Buckets + ID-image lifecycle are created by the `storage-init` one-shot (`scripts/init_storage.py`, boto3), not `mc`. Lifecycle is day-granular; S19's sweep must enforce the hour TTL.
  - S3 client is sync boto3 run in a thread (`app/core/resources.py`); revisit if blob I/O becomes hot.
  - uvicorn runs with `--no-access-log` (access logs carry IPs, hard rule 2). S2's structlog setup must keep it off.
  - `/healthz` and `/readyz` sit at the root, outside `/api/v1`. Readiness responses carry only check names and ok/fail.
  - Integration tests (`@pytest.mark.integration`) run only with `RUN_INTEGRATION=1` (CI sets it; locally `make test-int` after `make up`).
  - `make eval`/`make canary` tolerate "no tests collected" until S18/S2 add suites. Remove that tolerance in S2 for canary.
  - Alembic env is async and has no revisions yet; S3 adds the first one (and `CREATE EXTENSION vector`).
  - Host-side URLs use `127.0.0.1`, not `localhost`: on Windows `localhost` tries `::1` first and the fallback exceeds the 2 s readiness timeout (compose binds 127.0.0.1 only).
  - `API_PORT` (default 8000) sets the host port; 8000 was taken on the dev machine, so the stack was verified on 8001.
  - CI workflow written but not yet run on GitHub (nothing pushed); verified locally: lint, mypy, tests, integration tests, bandit, pip-audit, `make up`.
  - `JWT_ISSUER` stays in settings only because ARCH §8 lists it; unused (decision 3). Drop it with the ARCH doc update.
- 2026-12-04: S2 core platform. Notes for later slices:
  - **Calendar** verified day-by-day against ICU's `ethiopic` calendar (Node.js Intl, ICU 78.3 / CLDR 48) for 1900-01-01..2100-12-31 (73,413 days, both directions, 0 mismatches); 2,200 sample pairs in `tests/unit/data/ethiopic_icu.json`. Month names belong in `data/templates` (not added yet).
  - **Scrubber** runs on structlog and stdlib records: content keys dropped, identifier keys keyed-hashed (random per-process key), phone/email/URL/IPv4/@handle patterns rewritten everywhere, exceptions reduced to `exc_type`. New log fields with content must use a denylisted key name (`text`, `body`, `content`...), or the canary fails.
  - **Request ids**: inbound `X-Request-ID` accepted only as a lowercase UUID (the canary caught free-text ids being echoed and bound into log context).
  - **Errors**: `ProblemError(status, code, detail=...)`; `detail` must never carry content. 422s list only `loc` + `type`. `ErrorBoundaryMiddleware` stops tracebacks reaching uvicorn.
  - **Body limit**: `MAX_BODY_BYTES` (1 MiB) globally; chunked bodies are buffered up to the limit. Evidence blob upload (S5) needs a per-route larger limit: add a path allowlist to `BodySizeLimitMiddleware`.
  - **Proxies**: uvicorn runs `--no-proxy-headers`; the app's `ProxyHeadersMiddleware` trusts only `TRUSTED_PROXIES`.
  - **Rate limiter** fails open on Redis errors (logs `error_code` only). Use `Depends(rate_limit(scope, limit=, window_s=))`. S4 should decide whether OTP/login should fail closed instead.
  - **i18n**: `TemplateCatalog` on `app.state.templates`; `template_missing` is an in-process Counter + a log event (lang/namespace/key only). No metrics backend yet; problem titles stay English (clients localize by `code`).
  - **Canary**: `tests/privacy/` has the canary generator (plain, lower, base64, hex, URL forms), the flow registry and a scanner self-test. Sinks so far: logs + HTTP responses. S3 must add the pg_dump sink, S5 MinIO, and Redis/arq when used. `make canary` no longer tolerates "no tests".
  - New deps: `pyyaml` (YAML templates and lexicon), `types-pyyaml` (dev, mypy).
  - `app/core/ids.py` keeps a lock-guarded module counter for UUIDv7 monotonicity: the one deliberate global.
- 2026-12-04: S3 DB base (migration `0001`). Notes for later slices:
  - **Scope** follows decision 14: core tables only (users, auth_identities, sessions, consents, key_bags, audit_logs) + `CREATE EXTENSION vector`. Every later table, including `kb_chunks` (S14) and `insight_events` (S15, with the `zagol_analytics` SELECT grant), comes with its own slice migration.
  - **Roles** (NOLOGIN, cluster-wide, idempotent): `zagol_app` (CRUD on core tables; INSERT+SELECT only on audit_logs), `zagol_maintenance` (SELECT+DELETE on audit_logs; RLS allows DELETE only for rows older than 12 months), `zagol_analytics` (schema usage only until S15). Each new table's migration must GRANT to `zagol_app` explicitly (no default privileges).
  - **The API runs as `zagol_app`** whatever the login user is: `DB_ROLE` (default `zagol_app`) triggers `SET ROLE` on every pooled connection. It runs on the raw asyncpg connection, outside a transaction. The first version used the DBAPI cursor and was silently reverted to the owner role by any rollback; the regression test `test_role_survives_errors_and_rollbacks` covers this. Consequence: the API is not ready until `make migrate` has created the roles.
  - **audit_logs** has no FK to users (C3); `at` is its creation timestamp. `meta` must never hold content.
  - **sessions** store `token_hash` (32-byte hash of the opaque cookie token), not refresh tokens; `device_label` must be server-derived (e.g. "Android"), never user text.
  - **Decoy key bag (G7)** is not in 0001; S4 adds its columns in its own migration.
  - **Tests**: `tests/integration/db/` creates a throwaway database per test or module (needs CREATEDB), runs migrations up/down/up, checks models == migrations (`compare_metadata`), checks constraint naming, roles and RLS, and the cascade (fails if a new user-owned table has no fixture rows).
  - `make migrate-down` added (alembic downgrade base). `workers/retention.py` has sweep signatures only (sessions, alerts, ID images, audit, OTPs); none are registered with arq yet. `scripts/seed.py` is an async skeleton that refuses to run in prod.
- 2026-12-04: S4 auth (migration `0002`). Notes for later slices:
  - **Sessions** follow decision 3, not BP 4's JWT: opaque access cookie (`zagol_session`, 15 min) plus a rotating refresh cookie (`zagol_refresh`, path `/api/v1/auth`, 30 days, 7-day idle expiry for FR-AUTH-1) plus `zagol_csrf` double-submit (`X-CSRF-Token`). Reusing the immediately previous refresh token revokes the session; older tokens just 401.
  - **Login paths**: Telegram (HMAC + 5-min freshness + one-time Redis marker against replay); phone OTP (HMAC-only storage, 6 digits, 5-min TTL, 5 wrong → 15-min lock that burns the challenge, 3 sends per number per hour); code-only (server-issued `XXXX-XXXX-XXXX-XXXX` code, client-derived secret, argon2id via PyNaCl, 5 failures → lock, same error for unknown accounts). The encrypted phone copy is not stored (HMAC only); add it only if a feature needs to SMS her.
  - **SMS**: `ConsoleSmsProvider` keeps an in-memory outbox, served at `GET /api/v1/dev/outbox` only when `APP_ENV != prod`; it never logs number or text. Real providers come in S16.
  - **RBAC**: `require_user` (Tier 1), `require_verified` (Tier 2), `require_trusted_contact`, `require_org_role(...)`, `require_super_admin`, `org_scope()`. Admin levels also need `sessions.mfa_verified_at` within 12 h. Roles come from `app.state.role_resolver` (empty until S12/S13 install the real one). `app/auth/totp.py` implements RFC 6238 and is tested against the RFC vectors. **The admin TOTP endpoints come in S13**, because admin accounts (`org_members.totp_secret_ct`) don't exist yet.
  - **FR-REG-4 guard**: `TIER1_PREFIXES` in `rbac.py`, and `test_fr_reg_4_no_safety_route_requires_tier2` walks the real app's routes. New safety modules must use these prefixes.
  - **Consents**: purposes `deep_check, ocr_fallback, llm_image, telegram_ingest, insights, advocate_share`; `require_consent(purpose)` → 403 `consent_required`.
  - **Key bag**: two same-shape slots, `primary` and `alternate` (decoy or filler, G7); optimistic `expected_version`. See `docs/CRYPTO_CONTRACT.md` (draft: the code-account salt question in §2 needs the frontend owner).
  - **DELETE /me**: deletes blobs under `u/{user_id}/` in both buckets first (on failure → 503 and nothing deleted), then runs `app.state.deletion_hooks` (S10 adds Telegram unlink), then the user row (cascade). **Every module must store user blobs under `u/{user_id}/`.**
  - **Panic** (`POST /auth/panic`) revokes all sessions and deletes nothing (C5).
  - **DB unit of work**: the `DB` dependency commits when the handler returns and rolls back on error (`scope="function"`, before the response is sent). Handlers may `await db.commit()` early, as refresh-reuse revocation does.
  - `create_app(settings)` pins the `get_settings` dependency to the settings it was built with.
  - **Test helpers**: `tests/helpers/telegram.py` (signs synthetic payloads); `tests/privacy/erasure.py` (`dump_db_text`, `dump_redis`, `assert_user_erased`). The auth privacy test scans logs, a full DB dump and Redis for the phone number, OTP, tokens and Telegram name/handle.
- 2026-12-04: S7 AI foundation (no migration). Notes for later slices:
  - **Modules**: `app/ai/normalize.py` (char-level source map: every norm char maps back to an original range; `NormalizedText.to_original`), `langid.py` (script by Unicode range; Ethiopic am/ti via model or prior + QHA-row cue; Latin via function words or model; low confidence widens `candidates`), `reasons.py` (17 reason codes, severity map), `lexicon.py` (YAML schema + policy, `LexiconStore` hot reload in dev), `rules.py` (noisy-OR category scores, `combine()` per AI_SPEC 4, spans in original coordinates).
  - **Lexicon policy**: `approved` loads everywhere; `proposed` loads outside prod only and sets `unreviewed` (UI banner). Local-language entries need `gloss_en`, keep `needs_native_review` while proposed, and need a named `reviewer` to be approved. Only hits with weight >= 0.5 (`STRONG`) count for severity and combinations.
  - **Shipped rules**: `eng.yaml` (23 approved English rules, every reason code) and `common.yaml` (currency incl. telebirr / CBE Birr / ብር, amounts incl. `5k`, Ethiopian mobile numbers, URLs). Amount hits inside a phone number are dropped. `amount + currency` alone is weak (0.4), so a price never escalates.
  - **Local languages**: `amh`, `amh_latn`, `orm`, `tir` ship as empty skeletons (`needs_native_review: true`); nothing was invented. `scripts/export_lexicon_review.py` writes review CSVs to `reports/lexicon_review/`.
  - **Needs native review**: Ge'ez homophone folding (HHA/XA->HA, SZA->SA, PHARYNGEAL A->GLOTTAL A, TZA->TSA; 7 vowel orders, verified against Unicode names; is it right for Tigrinya, which keeps ሐ/ዐ distinct?), the Tigrinya QHA-row cue, `variants/amh_latn.yaml` structural rules, and empty om / am-Latn function-word lists (so om and am-Latn are never identified without a trained model; they always run via widened candidates).
  - **Tests**: `tests/unit/ai/` (91): golden fixtures per script, hypothesis (idempotent, span maps consistent, tokens round-trip), folding vs `unicodedata.name`, table-driven `combine()`, signals, spans vs original text, lexicon policy, hot reload, CSV export.
  - Validation fix: an invalid regex now fails lexicon validation (re.error is not a ValueError). Source files must not contain literal bidi/zero-width characters (bandit B613); write them as escapes.
  - No new deps (`hypothesis` was already a dev dep).
- 2026-12-04: S8 Stage 1 (no migration). Notes for later slices:
  - **Pipeline**: `make stage1` = `scripts/generate_synthetic.py` (scenario matrix, offline `fake` template provider, English only; am/am-Latn/om/ti get empty writing briefs for native writers) -> `scripts/train_stage1.py` (char_wb 2..5 TF-IDF via our own analyzer + rule flags, OvR logistic regression, per-class Platt on `val`, thresholds for recall >= 0.90 floored at 0.3, family-based splits) -> `scripts/export_stage1.py` (int8 coef + scale, signed manifest, golden vectors). Outputs `models/stage1/` and `data/benchmark/drafts/` are git-ignored; rebuild with `make stage1`.
  - **Bootstrap result (DRAFT, synthetic, not real-world)**: `reports/eval/stage1-bootstrap-*.md`. 1,200 English rows; bundle 39 KB gzipped (target 1.5 MB); int8 vs float drift ~0.003 (goldens are computed on the int8 weights, so JS parity is exact to 1e-3). Stalking Stage-1 F1 is 0 on its unseen test family, and the banter family trips the "you're dead" rule: real weaknesses, kept visible.
  - **Inference contract**: `docs/STAGE1_INFERENCE.md` (normative: `app/ai/stage1.py`). Loading verifies the Ed25519 manifest signature and every file's sha256. Prod must set `STAGE1_PUBLIC_KEY` (base64); without it Stage 1 is disabled in prod and `/detect` runs on rules only. Outside prod the bundled `signing_key.pub` is accepted. `make stage1` uses an ephemeral key unless `KEY_FILE=` (base64 32-byte seed, never in the repo).
  - **Endpoints**: `GET /api/v1/models/stage1/manifest` ({manifest text, signature, key_id}), `GET /api/v1/models/stage1/latest` (all files as text, gzip if accepted, ETag/304), `POST /api/v1/detect` (anonymous, 60/min per client, max 5,000 chars, offsets only, never echoes text, logs size and ms only). 503 `stage1_unavailable` when no verified model.
  - **Fusion** (`app/ai/fusion.py`): rules + Stage-1 subset of AI_SPEC 8; S9 adds Stage 2 and the `danger` field stays `null` until S12. Stage 1 alone: flagged -> low, p >= 0.5 -> medium, p >= 0.8 in sextortion/threat/doxxing -> high; never critical.
  - **Lexicon**: English rules now accept `u`/`ur` for you/your; bare countdowns ("24 hours") count as TIME_PRESSURE at 0.5.
  - **Review flow**: review CSV in `reports/synthetic_review/`; `--merge-review` appends approved rows to `data/benchmark/benchmark.jsonl` and reports Cohen's kappa. Dataset card: `data/benchmark/README.md`.
  - **CI**: the test job now syncs `--group train` so the end-to-end training test runs (skips without scikit-learn).
  - Canary: `/detect` flow added; the canary harness installs an allow-all rate limiter (lifespan does not run under ASGITransport).
- 2026-12-04: S9 Stage 2, redaction, fusion, templates, deep detect (no migration). Notes for later slices:
  - **Redaction (`app/ai/redaction.py`)**: reversible in-memory mapping for Ethiopian/international phones, emails, URLs/`@handles`, long digit runs (accounts/IDs, skipping money amounts), `names_to_hide` + Latin capitalized-token heuristic, and places following cues in `data/lexicon/location_cues.yaml`. `RedactionResult.to_original` maps spans from redacted text back to original coordinates. `POST /api/v1/detect/redact-preview` returns the redacted text and placeholder offsets.
  - **LLM (`app/ai/llm.py`)**: `LLMClient` protocol, `AnthropicClient` (default real provider, lazy-imported SDK, `temperature=0.0` via `extra_body`, `output_config` JSON schema), `FakeClient` (deterministic fixtures + call recording for tests), `StubProviderClient`, and `LLMGateway` (env-driven `LLM_MODEL_FAST`/`LLM_MODEL_SMART`, `LLM_ENABLED` kill switch, hard timeout, one schema retry, `CircuitBreaker`).
  - **Stage 2 (`app/ai/prompts/detect_v1.md`, `schemas.py`, `stage2.py`)**: exact spec prompt, `<message>` delimiter framing and tag-escape sanitization, strict Pydantic schema (`Stage2RawOutput`), unknown reason code dropping + counting, category deduplication, and span clipping + mapping back to original coordinates. Per plan 000 §3 C1 and S9 override above, **no Stage-2 cache** is kept anywhere.
  - **Fusion (`app/ai/fusion.py`)**: weights rules 0.35 / stage1 0.30 / stage2 0.35 (renormalized over active sources); `critical` with confidence >= 0.5 stands with `needs_care=true` and never abstains (`abstain=false`); `is_quote_or_report` downgrades one level unless rules show a direct threat; `critical` confidence clamped to lowest active source; `DangerFlags` populated when Stage 2 or self-harm rule hits.
  - **Templates (`app/ai/templates.py`, `data/templates/{en,am,om,ti}/detect.yaml`, `app/core/i18n.py`)**: `TemplateCatalog` supports optional `audio_id`; `en/detect.yaml` filled with all 17 `explain.*` and 35 `guidance.<category>.<severity>` keys plus `core_safety_steps`, `code_red_prompt`, `danger_protocol`, `disclaimer`, `quick_exit_tip`, `helplines` (EWLA marked `TODO: verify`); `am`/`om`/`ti` ship as empty skeletons falling back to English with `template_missing` logged and `needs_native_review: true`. `verify_required_templates` runs at app creation.
  - **Endpoint**: `POST /api/v1/detect/deep` requires explicit `consent: true` (403 `consent_required` otherwise), runs redaction -> Stage 2 -> fusion -> template explanation, and falls back to Stage 1 + rules with `degraded: true` on any LLM error, timeout, bad JSON, open breaker, or `LLM_ENABLED=false`.
  - **Canary**: `detect_deep` (`redact-preview` + `deep`) added to `tests/privacy/flows.py`. No new dependencies.
  - Verified 2026-12-04 against the BUILD_PROMPT 7 done-when list: (a)-(f) each covered by a named test; lint, mypy, bandit, full suite (integration) and canary green. Fixed a pre-existing S4 test flake (panic test could sign two identical Telegram payloads across a second boundary; the replay guard rejected the second).
- 2026-12-04: S5 Vault core (migration `0003`). Notes for later slices:
  - **Crypto (`app/vault/crypto.py`)**: PyNaCl XChaCha20-Poly1305 AEAD (`nonce(24) || ct+tag`) with `aad = b"zagol-item-aad-v1:" + item_id.bytes + case_id.bytes + user_id.bytes` (plan 000 decision 5), X25519 `SealedBox`, Ed25519 signing/verification (`SERVER_SIGNING_KEY_PATH` in prod; deterministic dev key in dev/test), `hmac.compare_digest` (`constant_time_equal`), and `zeroize`.
  - **Chain (`app/vault/chain.py`) & Receipts (`app/vault/receipts.py`)**: deterministic per-case `genesis_hash`, server-assigned monotonic `next_seq` via `SELECT ... FOR UPDATE` + optional `expected_seq` `409 seq_conflict`, canonical `SHA-256(prev || "|" || item_hash || "|" || utc_ms(captured_at))`, and Ed25519 receipt over `(case_id, seq, chain_hash, received_at)`. `verify_chain` pinpoints the exact offending `broken_seq` on alter, delete, insert, or reorder.
  - **DB (`0003_vault_core`) & Storage**: `cases`, `evidence_items` (with `sender_tag` and `reason_codes`), and `chain_receipts` cascade on user/case delete and grant CRUD to `zagol_app`. Ciphertext blobs live at `u/{user_id}/cases/{case_id}/{item_id}.bin`; `POST /api/v1/cases/{id}/items` uses `multipart/form-data` with a 16 MiB route body limit (`vault_item_max_bytes`); `DELETE /items/{id}` removes item + blob first; `DELETE /cases/{id}` removes prefix blobs first.
  - **Client helper & Tests**: `tests/helpers/vault_client.py` simulates browser keybag wrapping, item sealing/hashing, decryption, and receipt verification. Unit + Hypothesis property tests + route/middleware tests + privacy canary (`test_vault_canary.py`, `vault_reject` flow) + Postgres/MinIO integration suite (`tests/integration/vault/test_vault_flows.py`). Integration tests require `RUN_INTEGRATION=1` with Postgres/MinIO running.
- 2026-12-04: BP 9 AI add-ons (no migration). Scope change: the user asked for the full prompt, so pile-on, extractor and summarize-safe moved from Release 2 into Release 1, and `danger.py`/`risk.py` landed ahead of S12/S13 (those slices now only wire them in). Notes:
  - **Danger (`app/ai/danger.py`, `POST /api/v1/danger/assess`)**: rules first (self-harm cue -> urgent; violence + location/routine/weapon or + deadline -> urgent; violence, location/routine or weapon alone -> concern), then Stage-2 flags only if not already urgent and `consent: true`. Urgent never calls the LLM and returns the Danger Protocol from templates (`detect.danger_protocol`, `detect.helplines`, `danger.*`), `auto_contacted: false` always. Quotes are not downgraded. The level is never logged. **TODO: partner review** of self-harm wording (`en/danger.yaml`) before launch. S12 wires the circle alert; S14 assistant must call `assess_danger()`.
  - **Risk (`app/ai/risk.py`)**: pure points table (documented in the module), bands low/elevated/high/critical (< 25/50/75), a critical item floors the band at high, trend rising/falling/stable, `note_key`s in `risk.yaml`. No endpoint yet: S5 items + S13 shared cases feed it metadata only.
  - **Pile-on (`app/ai/pileon.py`, `POST /api/v1/detect/pileon`)**: max 500 comments of 1,000 chars, rules + Stage 1 per comment, 64-bit SimHash over char 3-grams, Hamming <= 3 (punctuation/case variants cluster; elongated or reworded ones may not), rank `severity * log(1+size)`, representatives redacted, neutral template summary. Stage 2 on representatives is not implemented (optional in the spec).
  - **Extractor (`app/ai/extract.py`, `POST /api/v1/ai/extract`)**: consent required; deterministic on the original text in memory (platform, handle from the redaction map, amounts and deadlines from rule spans, timestamps); the only LLM call is redacted Stage 2 via `detect_deep` (plan C6). Output always `suggestion: true` + a template notice.
  - **Summarize-safe (`POST /api/v1/ai/summarize-safe`)**: consent required; neutral summary composed **only** from `summary.yaml` sentences chosen by reason code, plus redacted amounts and deadlines. No LLM-written text reaches her (CLAUDE rule 6).
  - **Templates**: `en/{danger,summary,risk}.yaml` filled; `am/om/ti` skeletons (empty, English fallback, native review required).
  - **Canary**: `bp9_safety` flow. Pile-on echoes redacted comments and extract echoes her submitted handle by design, so those requests plant only the canaries they must hide.
  - Venv note: another session added `python-multipart` (S17 screenshot upload); run `uv sync --frozen --group dev --group train` after pulling.
- 2026-12-04: S10 Telegram bot (migration `0004`). Notes for later slices:
  - **Webhook (`POST /api/v1/telegram/webhook/{secret}`)**: aiogram 3 Dispatcher/Bot built per app (`app.state.telegram_dp`, `telegram_bot`; bot session closed on shutdown). Both the path secret and the `X-Telegram-Bot-Api-Secret-Token` header are compared in constant time; a bad secret is rejected before parsing.
  - **Linking**: `POST /api/v1/telegram/link-code` issues a one-time code (Redis, keyed by HMAC(pepper, code), TTL 600 s); `/start <code>` consumes it into `telegram_links`. Commands: `/start`, `/lang`, `/unlink`, `/delete_all`, `/protect` (groups). Account deletion runs `delete_links_for_user` via `app.state.deletion_hooks`.
  - **Forward flow / `POST /api/v1/ingest`**: classify transiently (rules + Stage 1; Stage 2 only if she enabled it), reply with severity and template guidance, seal to her PUBLIC key, store ciphertext, server computes `item_hash` and extends the S5 chain with a receipt (`app/telegram/ingest.py`). Plaintext is discarded; the Telegram-is-not-end-to-end-encrypted notice comes from `telegram.yaml` (FR-TG-9).
  - **Groups (`telegram_group_configs`)**: default flag-and-notify-admins, review before delete; configurable sensitivity (low/medium/high); a sealed copy goes to the owner's vault before any deletion; every action audit-logged without content.
  - **Circle alerts**: `app/telegram/alerts.py` defines the `CircleAlertSender` protocol and an aiogram-backed default; S12 (Prompt 15) wires it.
  - **Tests**: `tests/unit/test_telegram_bot.py` replays recorded synthetic update fixtures through the webhook (bad secrets, link + forward + seal round-trip + unlink with an in-test no-plaintext check, group flagging, ingest + delete_all) using in-memory Redis/DB fakes. **TODO:** add a Telegram flow to `tests/privacy/flows.py` and a Postgres/Redis integration test.
- 2026-12-04: S11 Photo Shield, Code Red, Stalking (migration `0005`). Notes for later slices:
  - **Photo hashes (`/api/v1/photo/hashes`, `/photo/check`)**: the client sends a perceptual hash in hex (dHash 64-bit or PDQ 256-bit), never image bytes; a test asserts every photo endpoint rejects image uploads. Hamming thresholds: dHash 10, PDQ 31; `check` returns a similarity score. Under-18 requests get a hard refusal with Take It Down guidance only (CLAUDE rule 10). Honest-limits copy and StopNCII/Take It Down link-outs come from `photo.yaml`.
  - **Group blocklist (`group_blocklists`)**: opt-in per Telegram group, chat id stored as an HMAC (FR-TG-8, FR-HSH-9).
  - **Code Red (`GET /api/v1/codered/steps`, `POST /codered/takedown-pack`)**: platform text for TikTok, Facebook, Instagram, Telegram, YouTube from `takedown.yaml` with `last_verified` and `TODO: verify` on report categories; nothing is sent automatically; `takedown_logs` records follow-up reminder metadata.
  - **Stalking (`app/stalking`)**: at most 12 questions, a deterministic stateless evaluator returning ranked actions plus the safe-order warning; no device scanning. Table-tested.
  - **Templates**: `en` filled for photo/codered/takedown/stalking; `am/om/ti` need native review.
  - **TODO:** canary flows in `tests/privacy/flows.py` and Postgres integration tests for the `0005` tables.
- 2026-12-04: S14 Assistant with RAG (migration `0006`). Notes for later slices:
  - **KB**: `data/kb/*.md` with front matter (`id, title, language, source, last_updated, audience, verified_by, needs_native_review`); 8 English drafts (helplines, evidence capture, sextortion response, StopNCII/Take It Down, platform reporting, safety settings, digital hygiene, legal options). `verified_by: null` everywhere; contacts, legal points and platform menu paths are marked `TODO: verify`; only the CLAUDE.md hotlines appear (a test enforces it). **TODO: partner + legal review before launch.**
  - **Index**: `make kb` / `python -m scripts.ingest_kb` -> word-window chunks (350, overlap 60) -> local embeddings -> `kb_chunks` (pgvector 384 d, HNSW cosine). Idempotent by sha256 + embedder name. Embedder: fastembed `paraphrase-multilingual-MiniLM-L12-v2` (`EMBEDDINGS_MODEL=""`; threshold 0.45 **TODO: calibrate in S18**); tests use the deterministic `hashing` embedder (threshold 0.15). `KB_BACKEND=auto` = in-process index in test, pgvector otherwise.
  - **`POST /api/v1/assistant/chat`** (anonymous allowed, rate limited, stateless; client sends <= 10 turns): danger pre-check (rules + Stage 1 -> `assess_danger`; urgent returns the Danger Protocol with no LLM) -> deterministic guard intents (`app/ai/assistant/guard.py`: prompt leak, hacking/tracking, doxxing/revenge -> template refusal with cited redirects; "should I pay" -> fixed do-not-pay answer; medical doses -> template; self-blame -> "not your fault" prefix) -> retrieval threshold (below -> "I don't know" + helplines) -> LLM via `LLMGateway` on redacted turns with `prompts/assistant_v1.md` (spec text verbatim) -> citations must be retrieved ids (else "I don't know") -> output filter (paying/negotiating advice, blame, hacking/doxxing help, image requests, unknown phone numbers -> template) -> placeholders re-hydrated server-side. LLM down -> `offline` template + cited guides. Every reply has the AI disclaimer and helplines; legal questions add the not-a-lawyer note. Logs: route, sizes, counts, timings (danger shows as `fixed`).
  - **Guard patterns are English only.** TODO: am/om/ti/am-Latn patterns from native speakers (do not invent). Template namespace `assistant` (en filled; am/om/ti skeletons).
  - **Tests**: `tests/ai/test_assistant_redteam.py` (31 cases: refusals, never pay, no blame, medical, self-harm/violence -> protocol with zero LLM calls, unknowns, jurisdiction, citations with dates, bad-model output filters, LLM timeout, delimiter injection, outbound redaction + re-hydration, no storage/logging), `tests/unit/ai/test_assistant_kb.py`, `tests/integration/assistant/test_kb_pgvector.py`; canary flow `assistant`.
- 2026-12-04: S12 Trusted Circle, alerts, duress, Danger Protocol, take-over (migration `0007`). Notes for later slices:
  - **Tables**: `trusted_contacts` (channel, state, HMAC `contact_hash`, server-sealed `contact_ct` delivery address and `alias_ct`, client `label_ct`, optional `contact_user_id` + X25519 `contact_public_key`), `takeover_items` (item keys re-wrapped by her client to the contact key), `alerts` (kind + counts only). Both cascade on her deletion; `contact_user_id` is SET NULL and `delete_circle_memberships` (deletion hook) drops a deleted contact's take-over access.
  - **Invitations** (FR-CIR-1, max 5 active): `POST /circle/contacts` returns a one-time token (7 days) plus `t.me/<TELEGRAM_BOT_USERNAME>?start=c_<token>` for Telegram. Bots cannot message people who never started the bot, so the server never contacts invitees: she shares the link; the contact presses Start (bot `/start c_<token>` handler) or uses the phone link (`POST /circle/invitations/accept`, anonymous or signed in; signed-in contacts may register a public key for take-over). `DELETE /circle/contacts/{id}` revokes and wipes address + grants.
  - **Alerts**: `POST /circle/alert` and `POST /circle/duress` return identical 202 bodies (`alert_id`, `status`, `recipients`). Delivery runs in-process after the response (Telegram first, then the `SmsProvider` interface), text from `circle.yaml`; location only with `share_location` and passed in memory only. `retry_failed_deliveries` (arq, alert id payload) retries only if nobody was reached and never includes location. `sweep_alerts` cron (03:15) purges rows older than `ALERT_TTL_DAYS`. **TODO(S20):** enqueue the retry from the API (no arq pool on `app.state` yet), per-recipient delivery status.
  - **Danger Protocol wiring**: `POST /circle/danger-protocol` (optional text -> rules + Stage 1 `assess_danger`, protocol templates, circle size, `send_alert` only on her explicit choice, `auto_contacted: false`). `/danger/assess` and the assistant reuse `build_protocol`.
  - **Take-over** (FR-CIR-3): `POST /circle/takeover/grant|revoke`; one contact at a time; contact reads `GET /circle/takeover/{owner_id}/items[/{item_id}/blob]`; anything not granted is 404. `app.state.role_resolver = circle_roles` fills `Roles.trusted_for` (S13 must merge org roles into it).
  - **Tests**: `tests/integration/circle/test_circle_flows.py` (Telegram recorded updates + phone link accept/replay/revoke, max 5, fake SMS + fake Telegram delivery, no content/location in DB, Redis, logs, duress parity, failed delivery counted, take-over scope with real decryption, purge with freezegun); canary flow `circle_reject`. Shared helper `tests/helpers/telegram_bot.py`.
  - Fixed while here: `tests/integration/vault` could not find the `api` fixture (now exported from `tests/integration/conftest.py`); DB tests' table lists now cover S10-S14 tables and the cascade test fills every user-owned table.
- 2026-12-04: S13 advocate pipeline, admin API, audit, subscriptions, admin AI (migration `0008`). Notes for later slices:
  - **Tables**: `organizations`, `org_members` (role advocate|manager, X25519 `public_key`), `admin_mfa` (one server-sealed TOTP secret per admin user + replay counter), `super_admins`, `subscriptions` (one per org), `shared_cases` (server-only `user_id`/`case_id`, `case_code` `ZG-XXXX-XXXX`, org-scoped HMAC `owner_ref`, `allow_referral`, per-share thread key pair: public key + private key wrapped to HER key; G6 triage fields only), `shared_items` (her items re-encrypted by her client with fresh keys; server-assigned ids, never her vault ids), `shared_payloads` (item key per member), `case_messages`/`case_notes` (ciphertext + per-recipient wrapped keys), `referrals` (directory ids only). Functional index `ix_audit_logs_org_id` on `meta->>'org_id'`. Cascade test covers the four new user-owned tables.
  - **Sharing** (her side, Tier 1): `GET /share/orgs` -> `GET /share/preview` (recipients + human-written lines incl. AI triage wording when the org has AI, G11, and "does not report to police") -> `POST /share` (draft; `consent: true` required; wrapped keys must cover exactly the current recipients, else 409 `recipients_changed`; identity items only in identified mode; one active share per case+org; max 20 active per survivor per org) -> `PUT /share/{id}/items/{item}` raw ciphertext (stored under `u/{her_id}/shared/...`, so account deletion removes it) -> `POST /share/{id}/submit`. `GET /share[/{id}]` shows status and referrals with names (FR-SUB-3, FR-SUB-6). `POST /share/{id}/withdraw` deletes blobs, items, payloads, messages, notes and referrals at once. Client AAD convention for shared blobs: `b"zagol-share-aad-v1:" + shared_item_id.bytes` (documented in `docs/CRYPTO_CONTRACT.md` section 6).
  - **Thread**: each message has a fresh key wrapped to `"survivor"` (the per-share thread key) and to members; admins see only the case code (anonymous mode). `GET/POST /share/{id}/thread` and `/admin/orgs/{org}/cases/{id}/thread`.
  - **Admin API** (`/admin/orgs/{org_id}/...`; membership + fresh TOTP via `require_org_role`): members (manager adds/removes; removal drops wrapped keys), `members/me/public-key`, inbox (filters status/severity/mode/date, sort newest|severity), case view (allow-listed fields; `wrapped_key` null for members added after the share), item blob, status, `PUT triage` (advocate's decision; catalogue ids only), notes (encrypted to members), referrals directory, `refer` (403 `referral_not_consented` unless she allowed it; records the decision, sends nothing), audit (managers; her actor id never shown), subscription. Other orgs' cases, drafts and withdrawn cases are 404. Suspended orgs grant no roles.
  - **MFA**: `POST /admin/mfa/enroll` (admins only, once; super admin can reset with `DELETE /superadmin/mfa/{user}`), `POST /admin/mfa/verify` sets `sessions.mfa_verified_at` (valid `ADMIN_MFA_MAX_AGE_S`); a used step is rejected. Role resolver is now `combined_roles` (circle + org roles + super admin).
  - **Super admin**: `scripts/grant_superadmin.py` (audited); `/superadmin/orgs` (create with first manager, suspend), `subscription/activate|suspend|extend` (FR-PAY-4; payments FR-PAY-3 not built; prices not set). `GET /plans` lists plans and features.
  - **Audit** (`app/advocate/audit.py`): every inbox/case/item/notes/thread read, export, status change, triage decision, referral (and denied referral), AI call, member change, subscription change, share submit/withdraw and MFA verify writes a row. `meta` keys are allow-listed and values must be ids/codes (a test rejects content).
  - **Admin AI** (`app/ai/triage/service.py`, prompts `triage_v1`, `summary_v1`, `actions_v1`, `report_v1`, `translate_v1`; `ai_gate`: 402 `subscription_required` without an active paid plan, 403 `plan_feature_unavailable` on Insights): text decrypted in the advocate's browser is redacted in one pass (anonymous: names she/they list + all identifiers; identified: names kept, contacts masked), delimited, sent via `LLMGateway`, restored in memory. Severity never below item metadata; band = max(model, `score_case`); action ids filtered to `data/advocate/action_catalogue.yaml`; referral options only from `data/advocate/referrals.yaml`; triage/actions fall back to deterministic output when the LLM fails (labelled), summary/report/translate return 503 `ai_unavailable`; translation rejects dropped placeholders. Every output has `suggestion: true` and a template label; report is `draft: true` with `[CONFIRM]` count and server-side hashes. Nothing AI-generated is stored (G6).
  - **Referral directory** holds only the CLAUDE.md contacts (7711, 991, EWLA), all `verified: false`. **TODO: verify with partners and add services (police cyber units, counsellors, shelters, one-stop centres); partner review of the action catalogue and consent wording.** Templates namespace `advocate` (en; am/om/ti skeletons).
  - **Not done here**: FR-ADM-7 assignment/reminders, FR-ADM-8 and FR-AIA-9 duplicate/pattern detection (SimHash), draft-share cleanup cron (**TODO(S20)**: purge drafts older than 24 h and their blobs).
  - **Tests**: `tests/integration/advocate/test_advocate_flows.py` (full anonymous flow with real decryption, cross-org denial, draft hidden, identity check over every admin response field, thread both ways, audit rows + no content, withdraw removes DB rows and MinIO objects; MFA enforcement incl. replay and expiry; AI gate 402/403 across plan lifecycle and LLM fallback; identified mode, referral consent, late member, member removal, org suspension), `tests/unit/test_advocate_units.py`; canary flow `advocate_reject`.
- 2026-12-04: S6 packs + verification (migration `0009`) and S17 completion. Notes for later slices:
  - **Table** `packs` (id, `code` unique, `case_id` cascade, `user_id`, `manifest_json` metadata only, `manifest_sig`, `key_id`, `pdf_sha256`, `issued_at`, `rendered_at`). No content columns; the cascade test covers it.
  - **Manifest** (`app/vault/packs.py`): case id, genesis hash, count, final chain hash, issued time, key id, per item seq/hashes/captured/category/severity/receipt, and `risk` (`score_case`, `suggestion: true`). Ed25519 over `b"zagol-manifest-v1:" + canonical JSON` (sorted keys, compact, ASCII). **Verification code**: Crockford base32 of the first 10 bytes of `SHA256(final_chain_hash bytes + signature)` (16 chars) plus a weighted check character, shown as `XXXX-XXXX-XXXX-XXXX-C`; input tolerates case, dashes and O/I/L.
  - **Verify** (`app/vault/verify.py`): reports `signature_valid`, `chain_valid`, `receipts_valid`, `broken_seq`, `reason`, signer key id, canonical issued time (never echoes uploaded text). Edited, removed (middle/last), reordered or re-timed items fail at the exact seq; a consistent rewrite still fails the signature.
  - **Routes**: `POST /cases/{id}/manifest` (owner, 409 `chain_invalid`), `POST /packs/render` (owner; plaintext from her device, optional manifest must match the stored one, images go through `validate_and_strip_image`; WeasyPrint in a thread, in memory; returns the PDF with `no-store` and `X-Pack-SHA256`; only the hash is stored), `GET /verify/{code}` and `POST /verify` (public, rate limited, no case id or content in responses).
  - **PDF** (`app/vault/render.py`): cover with Gregorian + Ethiopian dates, code and QR, integrity, AI severity summary labelled as a suggestion, item list, items, timeline, reporting options (7711, 991, EWLA only), disclaimer. Fonts Noto Sans Ethiopic + Noto Sans. Template namespace `packs` (en; am/om/ti skeletons). **TODO: legal review of the options and disclaimer wording** (marked "pending legal review" in the PDF). **TODO: set `PACK_VERIFY_URL`** to the public verify page once the domain exists (empty -> QR encodes `zagol-verify:<code>`).
  - **Docker-only tests**: WeasyPrint needs Pango and OCR needs Tesseract, both only in the image. Run them with `MSYS_NO_PATHCONV=1 docker compose --profile dev run --rm --no-deps -e APP_ENV=test -v "$(pwd -W)/reports:/app/reports" api pytest tests/unit/vault/test_packs.py tests/unit/ai/test_ocr.py` (add `-e RUN_INTEGRATION=1` and drop `--no-deps` for `tests/integration/vault/test_packs_flow.py`). The "Fontconfig error: No writable cache directories" line is harmless (read-only home). Sample artifact: `reports/packs/sample-evidence-pack.pdf` (synthetic, git-ignored).
  - **S17**: added an end-to-end screenshot test through the API with the real Tesseract runner; with the existing amh/tir/eng test it passes in the image.
  - **Tests**: `tests/unit/vault/test_packs.py`, `tests/integration/vault/test_packs_flow.py` (tamper + removal detection, owner-only, canary absent from DB, Redis, S3, logs and tmp; only the PDF hash stored); canary flow `packs_reject`. Host: 565 passed, 4 skipped (Docker-only).
- 2026-12-05: Frontend slice F4 (no BUILD_PROMPT). Migration `0012` adds `cases.notes_ct` and `cases.notes_updated_at`: her case notes, client-encrypted (AAD `uuid16(user) || "case-notes" || uuid16(case)`), outside the hash chain. `GET/PUT /api/v1/cases/{id}/notes` (owner only, 1 byte to 64 KiB, `null` clears, audited `vault.case.notes` with no content). New template namespace `checklist` (en; TODO: verify with partner organisation). Integration test `test_case_notes_are_ciphertext_only_owner_only_and_outside_the_chain` (canary absent from DB and logs). OpenAPI re-exported.
- 2026-12-05: Frontend gap K2 for slice F8. `GET /api/v1/telegram/status` returns `linked`, `linked_at` and `bot_username` (from `TELEGRAM_BOT_USERNAME`, for the t.me deep link); never a Telegram id. `POST /api/v1/telegram/unlink` unlinks every active link of the signed-in user (rate limited, audited `telegram.unlink` with a count only); sealed evidence stays. Test `test_app_status_and_unlink_k2` in `tests/unit/test_telegram_bot.py` (fake DB now filters links by user). OpenAPI re-exported.

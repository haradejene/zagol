# CLAUDE.md: Zagol backend

Zagol is a safety platform for women and girls in Ethiopia facing online abuse
(threats, sextortion, harassment, stalking, non-consensual images). This repo is the **backend**:
a Python/FastAPI modular monolith plus an AI layer. A PWA, a Telegram bot and a USSD/SMS channel
sit on top of it.

Loop the product serves: **SPOT** (detect) -> **SEAL** (tamper-evident evidence) -> **STOP**
(takedown and photo blocking) -> **SUPPORT** (circle, advocate, helpline).

## Read on demand (do NOT paste these into context; open the section you need)

- `docs/SRS.md`: what to build and why. Requirement IDs look like FR-DET-8, NFR-AI-4.
- `docs/ARCHITECTURE.md`: stack, repo layout, DB schema, crypto design, API list.
- `docs/AI_SPEC.md`: the AI pipeline, prompts, schemas, evaluation. Read before touching `app/ai/`.
- `docs/PROGRESS.md`: current status. Update it at the end of every task.
- `docs/plan/`: written plans. Save big plans here before coding.

## Hard rules (never break; tests enforce them)

1. **Synthetic data only.** Never create, request or store real survivor data, real IDs, real photos
   or real messages. Fixtures and demos are fictional and labelled synthetic.
2. **Never log content.** No request bodies, message text, OCR text, prompts, LLM responses,
   filenames, Telegram text, phone numbers or IPs in logs, traces, metrics or error reports.
   Log ids, sizes, timings and error codes only. A canary test checks this.
3. **Zero-knowledge vault.** The server never stores evidence plaintext or the user's private key.
   Evidence is stored as ciphertext (sealed to her public key). Plaintext may exist only in memory
   during one request (classification, PDF rendering) and must never be written to disk, DB, cache,
   queue, logs or object storage.
4. **No automatic reporting.** Nothing is sent to police, platforms or organisations without her
   explicit action. Advocate sharing is explicit, per case, and previewed.
5. **LLM access goes through `app/ai/llm.py` only**, always after `app/ai/redaction.py`.
   User text is untrusted data inside delimiters, never instructions. Temperature 0 for
   classification. If the LLM fails or times out, fall back to Stage 1 and say so.
6. **Crisis guidance is human-written templates**, not free-generated text. The model classifies and
   picks reason codes; localized templates speak. Never advise paying a blackmailer. Never blame her.
7. **Prefer false alarms over missed threats at `critical`.** Show confidence and "AI can be wrong".
8. **Privacy by default.** No third-party trackers. No analytics on content. Secrets come from
   env/secret manager, never from code or the repo. Never commit `.env`.
9. **Consequential actions need a human** (verification approval, referral, report to authorities).
10. **Under-18 photos are never processed.** Route to guidance only (FR-HSH-8).

## Commands

```
make up          # docker compose: api, worker, postgres(pgvector), redis, minio
make down
make migrate     # alembic upgrade head
make seed        # synthetic demo data
make test        # pytest (unit + integration)
make lint        # ruff + mypy
make eval        # AI benchmark and red-team suite, writes reports/eval/
make canary      # privacy canary test across logs, DB, storage, redis
make openapi     # export docs/openapi.json
```

## Layout (see docs/ARCHITECTURE.md section 3 for the full tree)

```
app/core        settings, logging scrubber, security middleware, errors, i18n, ethiopian calendar
app/db          models, session, alembic migrations
app/auth        tiers, sessions, telegram login, otp, rbac, consent, key bags
app/ai          normalize, langid, rules, stage1, redaction, llm, stage2, fusion, templates,
                extract, pileon, risk, assistant (rag), triage, eval
app/vault       cases, items, sealed boxes, hash chain, receipts, packs, verify
app/telegram    bot
app/photo       hash registry, check, code red, takedown templates
app/stalking    check-up engine
app/circle      trusted circle, alerts, danger protocol
app/advocate    sharing, threads, admin api, audit, subscriptions
app/insights    impunity map
app/channels    ussd, sms, content service
tests/          mirrors app/, plus tests/e2e and tests/privacy
data/           lexicon/, kb/, benchmark/, templates/ (versioned, reviewed by native speakers)
```

## Workflow

- **Plan first** for any task touching more than two files: write `docs/plan/NNN-slug.md`, state
  assumptions and open questions, then wait for approval. Use plan mode.
- Work in **vertical slices** following `docs/BUILD_PROMPTS.md`. One prompt = one slice.
- **Test as you go.** Each slice ships with tests. No slice is done with failing tests.
- Commit small with clear messages. Update `docs/PROGRESS.md` and the OpenAPI export.
- When context grows large, save plan and progress to `docs/PROGRESS.md`, then `/clear`.

## Definition of done (every slice)

- `make lint` and `make test` pass. New code is typed (mypy clean on touched modules).
- Acceptance criteria in the prompt are met and demonstrated by tests.
- `make canary` passes (no content in logs, DB, Redis, object storage).
- No new dependency without a one-line justification in the PR/commit message. Pin versions.
- Public behaviour is documented in OpenAPI descriptions; PROGRESS.md updated.

## Style

- Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2 async, Alembic. `ruff` and `mypy --strict` on `app/`.
- Small modules, explicit types, no global mutable state. Dependency injection through FastAPI deps.
- Errors use RFC 7807 problem+json with stable `code` strings. No stack traces to clients.
- All user-facing strings live in `data/templates/` per language (`am`, `om`, `en`, `ti`), never inline.
- Dates: store UTC; render Gregorian and Ethiopian calendar for packs and UI.

## Language and content rules

- Languages: Amharic (`am`, Ge'ez), Latin-script Amharic (`am-Latn`), Afaan Oromoo (`om`), English
  (`en`), Tigrinya (`ti`, beta). Mark machine-written local-language text `needs_native_review: true`.
  Never claim local-language strings are final until reviewed.
- Seed lexicon and templates are placeholders until native speakers review them. Keep review flags.

## When unsure

Ask one concise question or write the assumption in the plan. Do not invent legal claims, hotline
numbers, partner names or platform report categories; mark them `TODO: verify`.
Hotlines on the hackathon site: 7711 (GBV helpline), 991 (police), EWLA +251 11 550 8394.
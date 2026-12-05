# Zagol

Zagol is a safety and evidence-preservation platform for women and girls facing online abuse in
Ethiopia. This repository contains:

- `Backend/`: the Python API, worker, synthetic evaluation assets and local development stack.
- `frontend/`: the installable, offline-first web app (PWA), built with Next.js 16 and React 19.
  The phone does the private work (first-pass detection, encryption, photo hashing); the server
  never sees evidence in plain text.

Use synthetic data only; the system is not approved for real survivor data.

Live frontend: https://zagol-app-dvoe.vercel.app (see [Feature status](#feature-status) for what
currently works there).

## Quickstart

Requirements: Docker with Compose, GNU Make, Python 3.12, and [uv](https://docs.astral.sh/uv/).

```powershell
Copy-Item Backend\.env.example Backend\.env
Set-Location Backend
uv sync --frozen
make up
make migrate
make seed
make demo-e2e
```

`make seed` creates fictional users, an organization, encrypted demo cases, synthetic insight
events, a small synthetic benchmark subset, and knowledge-base entries. It refuses to run when
`APP_ENV=prod`. The command prints demo-only login credentials. `make demo-e2e` runs all 13 SRS
section 12 checkpoints against the API and local PostgreSQL, Redis, and MinIO services. It ends
with the synthetic survivor account and its sessions deleted; run `make seed` again to restore
that persona.

Useful commands:

| Command | Purpose |
|---|---|
| `make up` / `make down` | Start or stop the development stack; data volumes are retained |
| `make e2e` | Run the same demo flow as an integration test |
| `make test` | Run unit tests |
| `make test-int` | Run integration tests against the local services |
| `make openapi` | Export the API schema to `Backend/docs/openapi.json` |
| `make security` / `make audit` | Run static security and dependency checks |

The demo requires the Docker API container because PDF rendering depends on Pango/WeasyPrint
system libraries. The E2E test runs in CI with those libraries installed.

## Frontend (web app)

Requirements: Node.js 20.9 or newer. The app talks to the backend through its own origin: Next.js
forwards `/api/v1/*` to `BACKEND_ORIGIN`, so the browser never calls another domain.

```powershell
Set-Location frontend
npm install
"BACKEND_ORIGIN=http://127.0.0.1:8001" | Out-File -Encoding utf8 .env.local   # local API from docker compose
npm run dev          # http://localhost:3000 (service worker off in dev)
```

| Command | Purpose |
|---|---|
| `npm run build` / `npm run start` | Production build (includes the service worker at `/sw.js`) and server |
| `npm run check` | Typecheck, lint, API-type and content-pack freshness, unit tests |
| `npm run test:e2e` | Playwright privacy and safety tests against a production build on port 3100 |

Page-by-page manual test steps are in [`TEST.md`](TEST.md).

### Deploying on Vercel

1. Import the repository and set **Root Directory** to `frontend`. Framework preset: Next.js.
2. Under **Settings → Environment Variables** set `BACKEND_ORIGIN` to the public backend URL
   (for example `https://<your-api>.onrender.com`, no trailing slash).
3. Redeploy after setting or changing `BACKEND_ORIGIN`. The `/api/v1` forwarding rule is fixed at
   build time; without it the app falls back to `http://127.0.0.1:8000`, which does not exist on
   Vercel, and every sign-in, vault and detector-server call hangs.

The backend must be running and reachable on its own: open `<backend URL>/health` in a browser
before testing the app.

### Installing on a phone

The app is a PWA, so no app store is needed. Open the site, then use **Install app** in the menu
(home page menu, dashboard menu, Settings, or the bottom of `/calendar`).

- **Android:** use Chrome. The button opens Chrome's install dialog. Links opened inside Telegram or
  other in-app browsers cannot install: choose "Open in Chrome" first.
- **iPhone:** use Safari, tap Share, then "Add to Home Screen" (the button shows these steps).
- **Hidden version:** install from `/calendar` and the icon and name show as "Calendar".

### Languages

English, Amharic, Afaan Oromoo and Tigrinya; switch from the language menu on any screen. Strings
live in `frontend/public/locales/{en,am,om,ti}.json`. Amharic, Oromo and Tigrinya were
machine-written and are flagged `needsNativeReview`: a native speaker should review them before
real use.

## Feature status

Checked on 2026-12-05 with a production build against a local backend (31-step browser
walk-through, 20 Playwright end-to-end tests, 192 unit tests: all passing).

| Area | Feature | Status |
|---|---|---|
| Public | Home, Threat Check, Guides, Privacy, Sign in, Register, Verify, Calendar pages | Works |
| Detector | On-device quick check (English) | Works |
| Detector | Deeper server check with redaction preview and consent | Works |
| Detector | Screenshot text reading (on-device OCR, English and Amharic) | Works |
| Detector | Threat detection in Amharic, Oromo, Tigrinya | Not yet: needs native-speaker lexicons (`Backend/data/lexicon`) |
| Account | Register with account code + passphrase | Works |
| Account | Sign in with account code; wrong passphrase refused | Works (fixed 2026-12-05) |
| Account | Phone OTP sign-in | Not tested in this run; needs an SMS provider in production (local dev shows the code from the dev outbox) |
| Vault | Create case, seal text/file, notes, integrity check | Works |
| Vault | Export evidence PDF, share with advocate (preview first) | Works |
| Vault | PIN lock, duress PIN decoy vault, lock now, panic wipe, offline queue | Works |
| Photo Shield | Hash on device, save hash, check for match | Works (photo never leaves the phone) |
| Code Red | Build takedown pack | Works |
| Trusted Circle | Create invitation | Works |
| Stalking & Pile-on | 10-question check-up with ranked actions; comment grouping | Works |
| Assistant | Safety assistant chat | Works (template answers when no LLM is configured) |
| Telegram | Make a link code | Works (bot needs `TELEGRAM_BOT_TOKEN` on the backend) |
| Tier 2 | Request a vouch code | Works (fixed 2026-12-05) |
| Tier 2 | Vouch for someone, partner QR, ID + liveness | Request format fixed to match the backend; not yet tested end to end (needs a second verified member, a partner QR token, test ID images) |
| Community | Verified-member community | Works (needs Tier 2; chat text is English only) |
| Settings | Permissions (consents), sessions, text size, Install app card | Works |
| Safety | Quick Exit (tap and hold), disguise calendar with secret entry | Works |
| PWA | Install on Android (Chrome) and iPhone (Safari), offline app shell | Works |
| Admin | Admin preview pages | Pages load; real data needs an admin account with MFA |
| Content | Backend content-pack text in Amharic, Oromo, Tigrinya | Not yet: templates are empty until native speakers write them |

**Live site (2026-12-05):** the frontend at https://zagol-app-dvoe.vercel.app loads, installs and
works offline, but every feature that needs the server (sign in, register, vault, deeper check)
times out. The Render backend does not answer `/health`; check its logs, then set
`BACKEND_ORIGIN` on Vercel and redeploy (see [Deploying on Vercel](#deploying-on-vercel)).

## Environment

Copy `Backend/.env.example` to `Backend/.env` for development. Compose uses the file for local
credentials and settings; its checked-in values are development placeholders only.

Important settings:

| Variable | Purpose |
|---|---|
| `APP_ENV` | Runtime environment (`dev`, `test`, or `prod`) |
| `SECRET_KEY`, `HMAC_PEPPER` | Session/signing and identifier-HMAC secrets |
| `DATABASE_URL`, `REDIS_URL` | PostgreSQL and Redis connection strings |
| `S3_ENDPOINT`, `S3_ACCESS_KEY`, `S3_SECRET_KEY` | Evidence/object-storage connection |
| `STORAGE_BACKEND` | `s3` (default) or `postgres`: keep evidence blobs in the database (table `object_store`) when no S3 bucket is available; S3 keys are then not required |
| `SERVER_SIGNING_KEY_PATH` | Server Ed25519 signing key used for receipts and packs |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_WEBHOOK_SECRET` | Optional Telegram integration |
| `SMS_PROVIDER`, `SMS_API_KEY` | SMS provider selection; local development defaults to console |
| `LLM_PROVIDER`, `LLM_API_KEY`, `LLM_ENABLED` | Optional LLM integration; disabled by default |
| `STAGE1_MODEL_DIR`, `STAGE1_PUBLIC_KEY` | Local Stage 1 model and production artifact verification |
| `K_ANON_MIN` | Minimum released insight-cell size; defaults to 10 |

Compose overrides database, Redis, and object-storage hostnames inside containers. Host-side
commands such as `uv run pytest` use the `127.0.0.1` URLs in `.env.example`.

### Production profile

The `prod` profile sets `APP_ENV=prod`, requires non-placeholder `SECRET_KEY` and `HMAC_PEPPER`,
uses hardened read-only API/worker containers, and mounts the signing key as a Docker secret.
Before starting it, replace all development credentials in `.env`, configure a valid signing-key
file, and set `SERVER_SIGNING_KEY_FILE` to its host-side path. Start with `make up PROFILE=prod`.
Do not expose the bundled PostgreSQL, Redis, MinIO, or API ports directly to the public internet;
production network, TLS, backups, disk encryption, secret rotation, and monitoring require
deployment-specific configuration.

## Architecture

```mermaid
flowchart LR
    Client[Browser and low-bandwidth clients] -->|HTTPS / API| API[FastAPI application]
    TG[Telegram] -->|signed webhook| API
    API --> DB[(PostgreSQL)]
    API --> Redis[(Redis: short-lived state)]
    API --> S3[(S3-compatible object storage)]
    API --> Analytics[Analytics DB role]
    Analytics --> Events[(Anonymous InsightEvent rows)]
    Worker[Background worker] --> Redis
    Worker --> DB
    Worker --> S3
    API -. optional, redacted requests .-> LLM[LLM provider]
```

## Security and privacy

- The server handles plaintext transiently for detection, ingestion, OCR, configured AI tasks, and
  evidence-pack rendering. Vault evidence and shared content are encrypted before persistence.
- The server cannot recover a user's private vault key or decrypt vault objects on its own.
- Telegram sees messages users forward to its bot. SMS gateways see destination numbers and sent
  guidance. An enabled LLM provider receives redacted prompts; redaction is not a guarantee that
  every identifier is removed.
- USSD and SMS are guidance-only. Insight events contain coarse categories and no case/user IDs or
  free text; fixed releases apply k-anonymity and suppress small funnels/cells.
- Use synthetic data only. Review current limitations, retention, incident response, and controls in
  [`Backend/docs/SECURITY.md`](Backend/docs/SECURITY.md) before deploying or enabling integrations.

## API schema

The checked-in OpenAPI export is [`Backend/docs/openapi.json`](Backend/docs/openapi.json). Refresh it
after API changes with `make openapi` from `Backend/`.

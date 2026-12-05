# Plan 001: Frontend UI and backend integration

Status: draft for review · 2026-12-04 · Inputs: `frontend/CLAUDE.md`, `Backend/docs/SRS.md` (v1.0, all
sections), `Backend/docs/openapi.json` (110 routes), `Backend/docs/PROGRESS.md`, an audit of `frontend/src`.

## 1. Where we stand

**Backend.** Release 1 is mostly built. Every route the PWA needs for the demo exists, except:

- Impunity Map (S15);
- USSD/SMS simulator (S16);
- Tier 2 verification (S19).

It runs on `127.0.0.1:8001` on this machine; port 8000 is taken by another project.

**Frontend.** It is a Next.js 16 PWA with a new landing page. Of the 19 pages, 7 call the API:

- login and register;
- dashboard home;
- evidence vault;
- settings;
- share target;
- detector.

The libsodium crypto layer exists:

- key bag with primary and alternate slots;
- sealed item upload;
- chain and receipt verification.

The other 12 pages are static or demo data. These include the admin portal, assistant, Telegram, photo protection and community.

**Gap summary.** The backend is ahead of the UI. Wiring existing screens is not enough: about half the SRS Release 1 screens do not exist yet. Section 3 lists them. Four current behaviours also break the frontend hard rules and must be fixed first (section 2.1).

## 2. Audit findings

### 2.1 Hard-rule violations (fix before anything else)

| # | Finding | Rule | Fix |
|---|---|---|---|
| A1 | `src/app/sw.ts` uses Serwist `defaultCache`. Its `apis` rule caches same-origin `/api/` GET responses: case lists, item metadata, keybag, chain. | CLAUDE.md 4 | Replace with an allowlist: precache the app shell, `/locales`, `/models`, static assets. Make `/api/*` `NetworkOnly`. Add a test that the cache holds no `/api/` entries. |
| A2 | The share target service worker copies shared `title`, `text` and `url` into the redirect query string. Plaintext ends up in the URL, history and logs. | CLAUDE.md 3, FR-SHR-3 | Hold the shared form data in service worker memory under a random one-time id. Redirect to `?sid=<id>`. The page takes the data with `postMessage`, then the service worker drops it. |
| A3 | The anonymous detector sends text to `POST /detect` (server Stage 1). SRS FR-DET-8 and backend decision 7 say Stage 1 runs on the device; `/detect` is for internal channels. Judges check the network tab (SRS section 10). | FR-DET-8, demo scenario 1 | Port normalization, rules and Stage 1 to the browser (slice F3). Until then, label the server check ("checked on our server, not stored"). |
| A4 | Helplines are hard-coded in `lib/api/detector.ts`, `HomeLanding.tsx`, the assistant page and the admin referrals page. Only 6 of 19 pages use i18n, and there is no `ti` locale. | CLAUDE.md 8 | Move strings to the locale files. Helplines come only from the backend content pack (templates), never from inline numbers. |

### 2.2 Broken or missing wiring

| # | Finding | Fix |
|---|---|---|
| B1 | `/me` has no roles, so nothing tells the frontend a user is an advocate. Middleware reads a `zagol_role` cookie the backend never sets, so `/admin` always redirects. | Backend: add `GET /me/orgs` (org id, name, role, MFA state). Frontend: the admin layout calls it, with no cookie trust. |
| B2 | `lib/api/telegram.ts` calls `/telegram/status`, `/link-token` and `/disconnect`, which don't exist. The backend has `POST /telegram/link-code` → `{code, expires_in}`. | Rewrite the client. Backend: add `GET /telegram/status` and `POST /telegram/unlink` (FR-TG-7 needs unlink; the bot command exists). |
| B3 | `lib/api/admin.ts` targets `/admin/registrations\|cases\|referrals\|subscription`. The real routes are org-scoped `/admin/orgs/{org_id}/...` behind TOTP MFA. | Rewrite the admin client (slice F11). Registrations wait for S19. |
| B4 | The photo page computes hashes, but `/photo/hashes` and `/photo/check` are not called. | Wire them (slice F6). |
| B5 | The assistant page is static. `POST /assistant/chat` exists (stateless; the client keeps up to 10 turns in memory, FR-AST-7). | Wire it (slice F8). |
| B6 | There is no pack export or public verify page. `exportCasePdf` is gone, but nothing replaces it. | Slice F5. |
| B7 | There is no typed client. Types are written by hand in `types/index.ts` and will drift. | Add `openapi-typescript` (`npm run gen:api` from `Backend/docs/openapi.json`) plus a CI check that it is current. |
| B8 | Docs that `frontend/CLAUDE.md` refers to are missing: `docs/FRONTEND_INTEGRATION.md`, `docs/backend/*`, `docs/INTEGRATION_PROMPTS.md`, `docs/PROGRESS.md`. `integration.md` is stale: it says S10-S13 are todo and the port is 8000. | Slice F0 creates them. `integration.md` becomes `docs/FRONTEND_INTEGRATION.md`. |
| B9 | There is no test runner: no unit, component or Playwright tests. | Slice F0: Vitest plus Playwright. Add the privacy audits from section 5. |

### 2.3 Quality and performance

- The landing page ships `three` and `gsap`, plus two PNGs of 0.6 MB and 3.9 MB. NFR-PRF-4 asks for under 4 s on 3G.
  - Convert the images to AVIF or WebP with `next/image` (this also fixes the 6 lint warnings).
  - Lazy-load the WebGL scene only on capable devices.
  - Honour `prefers-reduced-motion` and low-bandwidth mode (FR-CHN-2).
- The quick exit goes to `google.com`; check that it calls `location.replace` and clears in-memory keys (FR-LND-5).
- Hosts: `npm run dev` now binds `0.0.0.0`, so the dev server is visible on the LAN. Keep it for phone testing only.
- The shell in this environment has `NODE_ENV=production`. Run `npm install --include=dev`, or dev packages go missing.

## 3. UI plan: screens and where they get data

Design rule: the new landing page is the visual reference. Existing screens keep their layout and get restyled to match. New screens use the same components (`components/ui`). Mobile first. Large targets. A quick exit on every screen.

### 3.1 Public (Tier 0, no account)

| Screen | Status | SRS | Backend |
|---|---|---|---|
| Landing `/` | new design, done | FR-LND-1..7 | none (emergency strip from the content pack) |
| Detector `/detector` | exists, rework | FR-DET-1..14 | on-device Stage 1 + `/models/stage1/*`; consented `/detect/redact-preview`, `/detect/deep`, `/detect/screenshot`; `/danger/assess` |
| Pile-on `/detector/pileon` | **new** | FR-DET-12 | `POST /detect/pileon` |
| Stalking check-up `/checkup` | **new** | FR-STK-1..5 | `GET /stalking/questions`, `POST /stalking/evaluate` (answers kept on the device) |
| Guides `/guides` | exists, content static | FR-SAF-9, FR-EVD-10 | KB articles (export the backend `data/kb` into the app build; cached offline) |
| Privacy `/privacy` | exists | FR-SAF-8 | static, i18n |
| Verify a pack `/verify` and `/verify/[code]` | **new** | FR-EVD-8 | `GET /verify/{code}`, `POST /verify` (upload the manifest JSON) |
| Circle invitation `/circle/accept` | **new** | FR-CIR-1 | `POST /circle/invitations/accept` |
| Danger Protocol `/help` | **new** | FR-CIR-5, FR-AST-4 | `POST /circle/danger-protocol` (signed in), with an offline fallback from templates |

### 3.2 Access and Safety Shield

| Screen | Status | SRS | Backend |
|---|---|---|---|
| Register `/register` | rework | FR-REG-1..3, 8 | `/auth/otp/*`, `/auth/telegram`, `/auth/code/register`, `PUT /me/keybag`. **Remove the ID and selfie step** (Tier 2 is S19, community only). |
| Sign in `/login` | wired | FR-AUTH-1 | `/auth/otp/*`, `/auth/code/login`, `/auth/telegram` |
| PIN lock (overlay) | **new** | FR-AUTH-2, FR-SAF-3 | `GET /me/keybag`. Unwrap with the PIN. Auto-lock zeroes keys. |
| Duress PIN | **new** | FR-SAF-4, FR-CIR-4 | the alternate key bag slot opens the decoy vault; optional `POST /circle/duress` |
| Panic wipe (gesture plus button) | **partial** (hook exists) | FR-SAF-5 | `POST /auth/panic`; clear caches, storage, keys and the service worker; explain that server copies stay |
| Disguise shell (Ethiopian calendar) | **new** | FR-SAF-2 | none. A second manifest (`/calendar` start URL, neutral name and icon), a working Ethiopian date converter, and a secret gesture or PIN to open the real app. |
| Settings | wired | FR-SAF-6, NFR-PRV-5 | `PATCH /me`, `/me/consents`, `/me/sessions`, `DELETE /me`, key bag change (version CAS) |

### 3.3 Signed-in dashboard (Tier 1)

| Screen | Status | SRS | Backend |
|---|---|---|---|
| Home `/dashboard` | wired | M1-M11 entry | cases summary; a **Code Red button** (FR-RED-1) and an "I need help" button (FR-CIR-2) |
| Vault `/dashboard/evidence` | wired | FR-EVD-1..12 | `/cases*`, `/items*`, `/cases/{id}/chain`; add search and filters (FR-EVD-11), blurred view, notes kept separate (FR-EVD-9), evidence checklist (FR-EVD-10) |
| Read it for me | **new** (in the vault) | FR-EVD-6 | `POST /ai/summarize-safe` (consented) |
| Suggest case facts | **new** (in the vault) | (AI add-on) | `POST /ai/extract` (consented) |
| Export pack | **new** (in the vault) | FR-EVD-7, 8 | `POST /cases/{id}/manifest` → choose items → decrypt locally → `POST /packs/render` → download; shows the code and QR |
| Share-in inbox `/dashboard/share-target` | wired, fix A2 | FR-SHR-1..7 | client seal → `POST /cases/{id}/items`; iPhone paste and upload flow |
| Photo Shield `/dashboard/photo-protection` | partial | FR-HSH-1..8 | `/photo/hashes`, `/photo/check`; an under-18 question first (guidance only) |
| Code Red `/dashboard/codered` | **new** | FR-RED-1..8 | `GET /codered/steps`, `POST /codered/takedown-pack`; guided capture into the vault; StopNCII and Take It Down links; report tracker |
| Assistant `/dashboard/assistant` | static | FR-AST-1..8 | `POST /assistant/chat`; history in memory only (opt-in to keep on the device, encrypted) |
| Trusted Circle `/dashboard/circle` | **new** | FR-CIR-1..4 | `/circle/contacts`, `/circle/alert`, `/circle/takeover/grant\|revoke` (re-wrap keys in the client) |
| Take-over view `/circle/[ownerId]` | **new** | FR-CIR-3 | `/circle/takeover/{owner}/items*`, `PUT /circle/memberships/{id}/public-key` |
| Share with an advocate `/dashboard/share` | **new** | FR-SUB-1..6 | `/share/orgs` → `/share/preview` → `POST /share` → `PUT /share/{id}/items/{item}` → submit; status, withdraw, encrypted thread |
| Telegram `/dashboard/telegram` | static | FR-TG-1, 7, 9 | `POST /telegram/link-code` (+ B2 backend additions) |
| Community | hide | M14 | Release 2. Hide behind a flag; do not demo it. |

### 3.4 Admin portal (advocates, managers, super admin)

| Screen | Status | SRS | Backend |
|---|---|---|---|
| MFA enrol and verify | **new** | FR-AUTH-3 | `/admin/mfa/enroll`, `/admin/mfa/verify` |
| Org picker and member key setup | **new** | FR-ADM-5 | `GET /me/orgs` (B1), `PUT .../members/me/public-key`; the member's X25519 key is generated and wrapped like her key bag |
| Inbox | static | FR-ADM-3, FR-AIA-1 | `GET .../inbox` (filters, sort by severity) |
| Case view | static | FR-ADM-4, 5 | `GET .../cases/{id}`, item blobs decrypted in the browser, status, triage, notes, thread |
| AI panel | static | FR-AIA-1..8 | `.../ai/triage\|summarize\|actions\|draft-report\|translate`; labelled as a suggestion; 402/403 plan states |
| Referrals | static | FR-ADM-6, FR-SUB-6 | `GET .../referrals`, `POST .../refer` (only with her consent) |
| Members and audit | **new** | NFR-SEC-5 | `.../members`, `.../audit` |
| Subscription | static | FR-AIA-6, FR-PAY-2 | `GET .../subscription`, `GET /plans` |
| Super admin | **new** | FR-PAY-4 | `/superadmin/*` |
| Registrations (Tier 2 queue) | static | FR-ADM-1, 2 | waits for backend S19. Hide until then. |
| Impunity Map | **new** | FR-INS-1..4 | waits for backend S15 (synthetic data) |
| USSD simulator | **new** | FR-CHN-3 | waits for backend S16 |

## 4. Integration slices (in order)

Ordered by the SRS demo scenario (section 12) and judging weight. Safety and privacy are 30 %, so the rule fixes come first. Each slice ends with: typecheck, lint, tests green, a `docs/PROGRESS.md` update, and a regenerated API client.

| Slice | Content | Done when |
|---|---|---|
| **F0** Foundations | Docs (B8); Vitest plus Playwright; `gen:api` typed client (B7); i18n framework with `en/am/om/ti` and a `needsNativeReview` flag; a script to sync the backend content pack (templates, KB, helplines) into `public/content` | `npm test` and `npm run test:e2e` run in CI; the client is generated from OpenAPI |
| **F1** Privacy hard rules | A1 service worker allowlist; A2 share-target handoff; storage audit test; network audit test (no cross-origin requests, no plaintext in URLs) | Playwright: zero `/api/` cache entries, no cross-origin requests, nothing sensitive in storage after every flow |
| **F2** Access and Safety Shield | Remove ID upload from register; PIN lock overlay plus auto-lock; duress decoy vault; panic wipe; disguise calendar shell; quick-exit hardening | Demo steps 3 and 13. Duress PIN opens the decoy; panic wipe leaves no local data; works offline. |
| **F3** On-device detector | JS ports of normalization, rules and Stage 1 (`STAGE1_INFERENCE.md`), checked against the golden vectors; model fetched, signature checked against a pinned key, cached; offline result under 2 s; consented deep check with redaction preview; screenshot OCR on the device (self-hosted `tesseract.js` with `amh`, `tir` and `eng` data, lazy-loaded), with a consented server fallback; Danger cue banner; "Save as evidence"; feedback stays local | Demo steps 1 and 2. Parity tests pass. The network tab shows nothing during an offline check. |
| **F4** Vault polish and share-in | Search and filters, blurred view, notes, evidence checklist, read it for me, case facts, iPhone paste and upload, offline encrypted queue (FR-CHN-1) | Demo step 4. Database view shows ciphertext only (backend canary). |
| **F5** Packs and verification | Export flow (manifest → choose items → render → download); public `/verify` pages; QR target `PACK_VERIFY_URL=<origin>/verify` | Demo step 6. A tampered manifest upload shows the broken seq. |
| **F6** Photo Shield and Code Red | Wire hashes and check; under-18 gate; Code Red steps, takedown pack, report tracker | Demo steps 7 and 8. The network tab shows only hashes. |
| **F7** Trusted Circle and Danger Protocol | Contacts, invitations, accept page, "I need help", take-over grant and view, danger protocol | Demo step 9 (fake Telegram in dev). |
| **F8** Assistant and Telegram | Assistant chat with citations and in-memory history; Telegram link code, status, unlink | Demo step 5 (bot side is backend). |
| **F9** Stalking check-up and pile-on | Check-up questionnaire and ranked actions; pile-on import and grouping | Pile-on summary appears without abusive lines shown by default. |
| **F10** Share with an advocate | Org list, preview, client re-encryption to recipients, submit, status, withdraw, encrypted thread | Demo step 10. Withdraw removes the org's copy. |
| **F11** Admin portal | MFA; org picker; member key; inbox; case view with browser decryption; status, triage, notes, thread; AI panel; referrals; audit; members; subscription; super admin | Demo step 11. A second org cannot see the case. |
| **F12** Accessibility, performance and offline | Simple-language mode, text scaling, screen reader pass, contrast; landing page weight; Lighthouse; offline core pages; low-bandwidth mode | Lighthouse PWA and accessibility ≥ 90; core pages work offline; first screen under 4 s on simulated 3G |
| **F13** Later-backend screens | Impunity Map (S15), USSD simulator (S16), Tier 2 verification and registrations queue (S19) | Built after the backend slices land |

The demo scenario is covered after F11. F12 runs alongside the others from F2 on.

## 5. Cross-cutting rules for every slice

- **Network audit (Playwright):** every request is same-origin. The anonymous detector offline flow makes no `/api` calls. Photo Shield sends hashes only.
- **Storage audit:** after each flow, `localStorage`, `sessionStorage`, IndexedDB and Cache Storage contain no keys, plaintext or API responses.
- **Crypto interop:** a vitest suite decrypts items sealed by `Backend/tests/helpers/vault_client.py` vectors, and the backend opens items the browser sealed. The pack manifest and receipt checks use the same vectors.
- **Synthetic data:** every fixture and demo text is labelled synthetic.
- **Consent screens** show what leaves the device before every deep check, screenshot upload, share and alert.
- **Strings:** all four locale files. Machine-written `am/om/ti` text is marked `needsNativeReview`. Helplines only from the content pack (7711, 991, EWLA +251 11 550 8394, all marked "verify before launch").

## 6. Backend changes the frontend needs

| # | Change | Needed by |
|---|---|---|
| K1 | `GET /me/orgs` (memberships, role, MFA state) | F11 |
| K2 | `GET /telegram/status`, `POST /telegram/unlink` | F8 |
| K3 | A client bundle export: normalization tables, rule lexicon (versioned with the Stage 1 manifest), normalization golden vectors | F3 |
| K4 | A content pack export endpoint or build artifact: templates, helplines, KB articles, Code Red steps per language | F0 |
| K5 | Set `PACK_VERIFY_URL` to the frontend `/verify` origin | F5 |
| K6 | Crypto interop vectors as JSON (key bag, item seal, sender fields, share re-wrap) | F0, F10 |

## 7. Decisions needed (defaults in bold)

1. **On-device OCR:** **self-hosted `tesseract.js` with `amh`, `tir` and `eng` data (about 15 MB, lazy-loaded, cached once)**, or server OCR only behind consent (smaller app, weaker privacy story).
2. **Disguise:** **one PWA with a second manifest and a calendar start page**, or a separate disguise build.
3. **Admin portal:** **same Next.js app under `/admin`**, or a separate app. The same app is faster. A separate one keeps admin code out of the survivor bundle.
4. **Landing page effects:** **keep the WebGL scene, but load it only on capable devices with good connections; static image otherwise**, or drop it.
5. **Order:** **F1 and F2 first (safety and privacy score)**, or F3 first if the detector demo matters most.

# Frontend progress

Slices are defined in `docs/INTEGRATION_PROMPTS.md`. Backend status: `../Backend/docs/PROGRESS.md`.

| Slice | Status | Notes |
|---|---|---|
| F0 Foundations | done (2026-12-04) | Typed client (`gen:api`, `check:api`); Vitest and Playwright; i18n `en/am/om/ti` (`ti` beta, falls back to English); content pack sync; `HelplineStrip` |
| F1 Privacy hard rules | done (2026-12-04) | SW allowlist; share-target hand-off; e2e network and storage audits |
| F2 Access and Safety Shield | done (2026-12-04) | PIN lock gate and auto-lock; duress PIN opens a decoy vault; panic wipe (hold Quick Exit or Settings); disguise calendar at `/calendar`; change PIN and second PIN in Settings. Limits below |
| F3 On-device detector | in progress (2026-12-04) | Quick check runs on the device (normalization, rules, Stage 1, fusion ported; 129 parity tests); verified model cached for offline; danger banner; "Save as evidence"; deep check gated on the redaction preview; screenshot text read on the device (tesseract.js, amh/tir/eng), server OCR only with consent. Left: local feedback |
| F4 Vault polish and share-in | done (2026-12-05) | Item filters (type, severity, dates, blind sender tag); blurred view with in-memory image preview; encrypted case notes (new backend field); evidence checklist; read it for me and case facts on the device; paste and screenshot upload (iPhone); offline encrypted queue (FR-CHN-1). 3 new e2e, 7 new unit tests |
| F5 Packs and verification | done (2026-12-05) | Vault `ExportPackModal` (issues signed manifest, decrypts selected items in memory, renders PDF via `/api/v1/packs/render`, downloads PDF + manifest JSON + code/QR link); public `/verify` and `/verify/[code]` (code lookup, manifest+signature upload with `broken_seq`, client-side PDF SHA-256 check); `PACK_VERIFY_URL` added to `Backend/.env.example` (K5); unit + Playwright e2e tests |
| F6 Photo Shield and Code Red | done (2026-12-05) | Wired `/photo/hashes`, `/photo/check`, `/photo/group-blocklist`, `/codered/steps`, and `/codered/takedown-pack` in `/dashboard/photo-protection`; hashes computed on-device (never image bytes); under-18 gate shows Take It Down guidance only; Code Red steps, platform takedown packs (`auto_submitted: false`), and session follow-up tracker; unit test |
| F7 Trusted Circle and Danger Protocol | done (2026-12-05) | Added `/dashboard/circle` (contacts, Telegram/phone invitations, "I Need Help" alert with opt-in location, Danger Protocol, take-over grant/revoke with client-side X25519 key re-wrapping, and contact take-over item decryption) and public `/circle/accept`; unit + Playwright e2e tests |
| F8 Assistant and Telegram | done (2026-12-05) | Assistant on `POST /assistant/chat`: last 10 turns kept in page memory only, citations, disclaimer, danger protocol, offline template. Telegram: real status, one-time code with countdown and deep link, confirmed unlink (backend K2 added). No new e2e (typecheck and lint only) |
| F9 Stalking and pile-on | done (2026-12-05) | Added `/dashboard/stalking` with stateless stalking check-up (`/stalking/questions`, `/stalking/evaluate`, ranked actions + safe-order warning) and pile-on grouping (`/detect/pileon` with `.txt`/`.csv` import and abusive representative lines hidden by default) |
| F10 Share with an advocate | done (2026-12-05) | Added `ShareAdvocateModal` & `SharedCasesPanel` in Evidence Vault (`/share/orgs`, `/share/preview`, client-side X25519 + secretbox re-encryption, draft/blob upload/submit, withdraw, and encrypted case thread) |
| F11 Admin portal | done (2026-12-05) | Wired `/admin`, `/admin/cases`, `/admin/referrals`, `/admin/subscription` with MFA enroll/verify, org picker (K1 UUID + `/superadmin/orgs`), in-memory X25519 member key, browser decryption of shared items & threads, status/triage/notes/referrals, gated AI panel, members, audit, and super-admin controls; removed static demo numbers from `content.test.ts` allowlist |
| F12 Accessibility, performance, offline | done (2026-12-05) | Added in-memory text scaling (100%/115%/130%) and simple-language mode in Settings (`useAccessibility`), skip-to-main-content links and `#main-content` landmarks across public, user, and admin shells, and `tests/e2e/a11y.spec.ts` landmark/network audit |
| i18n full coverage | done (2026-12-05) | Every screen (home, public, dashboard, admin) uses `t()` in en/am/om/ti; English bundled so keys never flash; `<html lang>` follows the locale; `<T>` for server components; lib functions return keys. Browser check: 87–99% of visible text changes per page in each locale, choice persists after reload, no page errors. am/om/ti strings are machine-written (`needsNativeReview: true`). Left: backend content pack `Backend/data/templates/{am,om,ti}` is still empty skeletons for native speakers, so stalking questions, assistant/telegram notes and helpline names stay English |
| F13 Later-backend screens | partial (2026-12-05) | Wired S19 Tier 2 verification (`/dashboard/verification` + `/admin/registrations` queue/decision/revoke) and k-anonymous org insights client (`getOrgInsightsOverview`); public Impunity Map (S15) and USSD simulator (S16) remain blocked until backend endpoints are added |

## Design language (all screens except the home page)

Calm, professional and mobile first (updated 2026-12-04). The home page keeps its own fixed colours,
system font and pink browser bar; app screens opt in with the `app-shell` class.

- **Colours** (tokens in `src/app/globals.css`): warm canvas `#FAF7F4`, white cards with `#E8E0D8`
  borders, calm teal `#0F766E` for the one main action, brand rose `#B94A64` only for small accents,
  danger `#B42318` only for panic and delete. Every text pairing passes WCAG AA (ratios in the file).
- **Type:** Noto Sans and Noto Sans Ethiopic (self-hosted with `@fontsource-variable`, so Amharic and
  Tigrinya render well and nothing is fetched from a CDN). Page titles `text-2xl sm:text-3xl
  font-bold`; body 15 to 16px; inputs 16px so iOS does not zoom on focus.
- **Mobile first:** phone layout is the default, desktop adds a sidebar from `lg`. Touch targets are
  at least 44px (48px for buttons and inputs). Phones get a slim top bar with Quick Exit always
  visible, bottom tabs and a "More" sheet; modals open as bottom sheets.
- **Calm patterns:** one primary button per area, plain-language copy (no crypto jargon in the
  interface), helpful empty states, no giant display type or watermarks outside the home page.
- Shared pieces: `components/brand/ZagolLogo`, `components/layout/*` (Header, both shells, Quick Exit,
  language switcher), `components/ui/*`, `components/safety/*`.

## Home page notes

- Zoom fix (2026-12-04): the header and hero artboard sized everything from the viewport width, so
  zooming out left them huge while later sections shrank. Their unit is now capped at 1px and the
  1440px artboard is centred, so they scale with zoom like the rest. At 100% nothing changes.
- A debug badge ("progress: … · Scene … ") from the story animation shows in production builds.

## F2 limits and follow-ups

- **Unlocking needs a connection.** The wrapped key bag is fetched from the server each time; it is
  not stored on the device. Decision 2026-12-04: F4 adds an offline queue only; offline unlock (and
  so offline duress) is not planned.
  Panic wipe works offline (tested).
- **Silent duress alert (FR-CIR-4) is not sent yet.** `POST /circle/duress` exists, but there is no
  opt-in she controls (no consent purpose for it), and alerting without one breaks rule 5. Planned
  for F7 with backend gap K7.
- **The decoy covers the vault, dashboard counts and share inbox.** Other screens (Photo Shield
  hashes, Telegram, Circle, sessions) still show the real account; each slice must check the open
  slot (`getUnlockedVaultKeys().slot`) and show an empty state in the decoy.
- **Decision needed:** in the decoy vault, "Delete my account" deletes the real account.
- Lock preferences live in memory and reset to the defaults (5 min idle, 1 min in background) on reload.
- The disguise opens the real app by holding the month name for 2 seconds; there is no PIN entry
  inside the calendar.

## F3 notes and follow-ups

- **Parity (K3, done here):** `Backend/scripts/export_client_vectors.py` writes `models/client/lexicon.json`
  (approved entries, variant rules, function words) and `vectors.json` (40 synthetic inputs with the
  reference normalize, langid, rules and detect outputs). `npm run sync:content` copies them, a Stage-1
  test fixture and the dev signing key (`src/lib/detector/pinnedKey.generated.ts`); `check:content`
  fails when they are stale. Offsets are code points, as in Python; spans also carry UTF-16 offsets.
- **Python regex in JS:** lexicon patterns are Python `re` syntax. `src/lib/detector/pyRegex.ts`
  makes `\b`, `\w` and `\d` Unicode-aware like Python and refuses syntax it cannot translate.
  Combining-mark detection uses `\p{Mn}\p{Me}` (Python uses the canonical combining class).
- **Model:** fetched from `/api/v1/models/stage1/latest`, verified (Ed25519 manifest signature, every
  file's sha256 and size, bundle digest, normalization version) and kept in Cache Storage
  `zagol-models-v1` under `/models/stage1/latest`; every load re-verifies. Production must set
  `NEXT_PUBLIC_STAGE1_PUBLIC_KEY` to the prod signing key (the dev key is the fallback). No verified
  model: rules only, and the result says "Basic check".
- **Save as evidence:** the text moves to the vault screen in memory only (client-side navigation);
  a reload or panic wipe drops it.
- **On-device OCR:** `src/lib/ocr/onDevice.ts` runs `tesseract.js` 7.0.0 (LSTM engine, `amh`, `tir`,
  `eng` `best_int` data from the pinned `@tesseract.js-data/*` packages). `scripts/sync-ocr.mjs`
  (run by `predev` and `prebuild`) copies the worker, the core and the data into
  `public/models/ocr/` (git-ignored, about 17 MB on disk; a phone downloads one 3.9 MB core plus
  5.6 MB of data, once). The files are not precached; the service worker caches them cache-first in
  `zagol-ocr-7.0.0` (bump the name when the packages change). The image is redrawn on a canvas (no
  EXIF reaches the engine), nothing goes to IndexedDB (`cacheMethod: "none"`), and the worker is
  terminated after each read. The server OCR stays as a consented fallback under "Read it on our
  server instead".
- **Left in F3:** local feedback ("was this right?") kept on the device. The quick check no longer
  calls `POST /detect`.

## F4 notes and follow-ups

- **Notes (FR-EVD-9):** backend migration `0012` adds `cases.notes_ct` and `notes_updated_at`;
  `GET/PUT /cases/{id}/notes` (64 KiB cap, owner only, audited as `vault.case.notes`, outside the
  hash chain). The client seals a fresh key to her public key; AAD is
  `uuid16(user) || "case-notes" || uuid16(case)`, so notes cannot be moved to another case or user.
- **Filters** run on the server over metadata it already has (category, severity, captured date).
  Sender search sends only the keyed HMAC of what she typed (`senderTagFor`), so it matches the
  exact sender as saved, never part of it.
- **Read it for me and case facts** port `compose_summary` and `extract_facts` to
  `src/lib/vault/readForMe.ts`. They run on the decrypted text in memory with the on-device detector
  and speak only through the `summary` templates (amounts and deadlines are quoted, as on the
  server). Facts are suggestions; nothing is saved until she adds them to her notes.
- **Checklist** text is the new backend template namespace `checklist` (en only; TODO: verify with a
  partner organisation). Ticks live in memory only.
- **Offline queue (FR-CHN-1):** an item saved without a connection is sealed first, then the
  ciphertext and server metadata (no `expected_seq`) wait in IndexedDB `zagol-outbox`. They upload
  in order on the `online` event and when the vault opens; a 409 `duplicate_item` counts as sent;
  other refusals stay listed with Discard. The queue shows only cases the open PIN can decrypt.
  Panic wipe deletes it with every other database. Unlocking still needs a connection.
- **Fixed:** Serwist reloaded the page when the connection came back (`reloadOnOnline` defaults to
  true), which locked the vault and dropped unsaved text. `PwaProvider` now turns it off.
- **iPhone:** no Web Share Target on iOS, so the share inbox and the add-item form have Paste
  (`navigator.clipboard.readText`, with a typed fallback) and a screenshot picker.
- **Left:** a decrypted image is shown through an object URL revoked once drawn; PDFs and other files
  are not previewed. Case facts decrypt every text item of the case one by one (fine for tens of
  items; batch it if cases grow large).

## Open items

- `am`/`om` strings and all templates in `am/om/ti` need native review; `ti` has no strings yet.
- Helplines (7711, 991, EWLA) are marked unverified until partners confirm.
- Allowlisted inline helpline numbers: the frozen home page footer and the admin referrals demo (F11).
- Some screens still show developer labels (for example "FR-REG-4" badges, "S13 advocate pipeline");
  replace them as each slice touches its screen.

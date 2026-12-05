# Integration prompts (one slice per prompt)

Run the slices in order. Each prompt is self-contained: paste it into a new session in `frontend/`.
Background for every slice: `CLAUDE.md` (hard rules), `docs/plan/001-ui-integration-plan.md`
(audit, screen map, slice table), `docs/FRONTEND_INTEGRATION.md` (contract), and
`../Backend/docs/openapi.json` (API source of truth).

Every slice ends with: `npm run check` green, `npm run build` green, `npm run test:e2e` green,
`docs/PROGRESS.md` updated, and `npm run gen:api` re-run if the backend changed.
Do not change the home page (`src/app/page.tsx`, `src/components/home/*`). New and changed screens
follow the home design language (pink frame, sculpted cream panels, emerald actions; see `docs/PROGRESS.md`).

---

## F0 Foundations (done)
Typed client generated from OpenAPI; Vitest and Playwright; i18n with `en/am/om/ti` and a
`needsNativeReview` flag; content pack synced from `Backend/data` into `public/content`;
`HelplineStrip` replaces hard-coded helplines.

## F1 Privacy hard rules (done)
Service-worker cache allowlist; share-target hand-off through the service worker (URL carries only a
one-time id); Playwright network and storage audits for public pages, detector, vault and share target.

## F2 Access and Safety Shield (done; limits in `docs/PROGRESS.md`)
Implement plan section 3.2: remove ID upload from register (Tier 2 is S19); PIN lock overlay with
auto-lock on inactivity and backgrounding; duress PIN opens the decoy vault; panic wipe (`POST /auth/panic`
plus local zeroing) works offline; disguise calendar start page with a second manifest; quick-exit
hardening (Esc twice, history replace). Tests: duress opens decoy, panic leaves no local data, offline.

## F3 On-device detector (in progress; see `docs/PROGRESS.md`)
Port normalization, rules and Stage 1 to TypeScript following `../Backend/docs/STAGE1_INFERENCE.md`;
check against the golden vectors (backend gap K3). Fetch the model, check its signature against a pinned
key, cache it under `/models/`. Offline result under 2 s. Consented deep check with redaction preview;
on-device OCR (self-hosted `tesseract.js`, `amh/tir/eng`, lazy-loaded) with consented server fallback;
Danger cue banner; "Save as evidence". Tests: parity vectors; no network during an offline check.

## F4 Vault polish and share-in
Search and filters, blurred view, notes, evidence checklist, read-it-for-me, case facts, iPhone paste and
upload, offline encrypted queue (FR-CHN-1). Test: database shows ciphertext only (backend canary).

## F5 Packs and verification
Export flow: manifest, choose items, render, download (`/cases/{id}/manifest`, `/packs/render`). Public
`/verify` pages; QR target `PACK_VERIFY_URL=<origin>/verify` (backend K5). Test: a tampered manifest
shows the broken sequence number.

## F6 Photo Shield and Code Red
Wire `/photo/hashes` and `/photo/check` (hashes only leave the device); under-18 gate is guidance only;
Code Red steps, takedown pack, report tracker. Test: network shows only hashes.

## F7 Trusted Circle and Danger Protocol
Contacts, invitations, accept page, "I need help", take-over grant and view, danger protocol.

## F8 Assistant and Telegram
Assistant chat with citations and in-memory history; Telegram link code, status, unlink (backend K2).

## F9 Stalking check-up and pile-on
Questionnaire and ranked actions; pile-on import and grouping; abusive lines hidden by default.

## F10 Share with an advocate
Org list, preview of what leaves the device, client re-encryption to recipients, submit, status,
withdraw, encrypted thread (backend K6 vectors).

## F11 Admin portal
MFA; org picker (backend K1); member key; inbox; case view with browser decryption; status, triage,
notes, thread; AI panel; referrals from the API (then drop the admin referrals entry from the
helpline allowlist in `tests/unit/content.test.ts`); audit; members; subscription; super admin.

## F12 Accessibility, performance and offline
Simple-language mode, text scaling, screen-reader pass, contrast; landing weight; Lighthouse PWA and
accessibility at 90 or more; core pages offline; first screen under 4 s on simulated 3G.

## F13 Later-backend screens
Impunity Map (S15), USSD simulator (S16), Tier 2 verification and registrations queue (S19).

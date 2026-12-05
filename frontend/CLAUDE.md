# CLAUDE.md: Zagol frontend (PWA) integration

This repo is the **client** for the Zagol backend: an installable, offline-first PWA for women and girls
facing online abuse in Ethiopia. The UI already exists. Your job is to **integrate it with the backend**
and fill only the gaps the audit finds. The client does the private work (detection first pass, encryption,
photo hashing); the server is blind to evidence.

Loop: **SPOT** -> **SEAL** -> **STOP** -> **SUPPORT**.

## Read on demand (open the section you need; do not paste whole docs)

- `docs/FRONTEND_INTEGRATION.md`: contract, crypto flows, storage rules, screen-to-endpoint map.
- `docs/plan/001-ui-integration-plan.md`: audit, screen map, slices. `docs/INTEGRATION_PROMPTS.md`: one prompt per slice.
- `docs/PROGRESS.md`: slice status and the design language for non-home screens.
- `../Backend/docs/openapi.json`: the API source of truth (`npm run gen:api` generates `src/lib/api/schema.d.ts`).
- `../Backend/docs/ARCHITECTURE.md` (sections 5 and 6), `../Backend/docs/AI_SPEC.md` (sections 2, 5, 7),
  `../Backend/docs/CRYPTO_CONTRACT.md`, `../Backend/docs/STAGE1_INFERENCE.md`.
- Golden vectors: not exported yet (backend gaps K3, K6 in `docs/FRONTEND_INTEGRATION.md` section 6).
- `../Backend/docs/SRS.md`: requirement IDs (FR-..., NFR-...).

**Source of truth order:** backend code and tests > OpenAPI > ARCHITECTURE/AI_SPEC > SRS. Never guess a
wire format, AAD encoding or hash input: read the backend code and the parity vectors.

## Hard rules (tests enforce them)

1. **Synthetic data only** in demos, fixtures and tests.
2. **No third-party requests.** No CDNs, analytics, trackers, remote fonts, remote model files. Everything is
   self-hosted. A Playwright test fails on any cross-origin request.
3. **Keys and plaintext live in memory only.** The unwrapped private key, item keys and decrypted evidence
   are never written to localStorage, sessionStorage, IndexedDB, Cache Storage, URLs, logs or the console.
   Lock and zero them on inactivity, backgrounding (configurable), duress and panic.
4. **Never cache API responses that can contain user content.** The service worker caches only the app
   shell, model/artifacts, templates and static assets (allowlist, not denylist).
5. **No automatic reporting or sharing.** Every share, takedown or alert is an explicit user action with a
   preview of what leaves the device.
6. **Consent before any content leaves the device** (deep check, screenshot upload, share to advocate),
   with the redaction preview where the backend provides it.
7. **Safety first UI:** quick exit on every screen, no blame language, neutral notification text, disguise
   mode available, duress PIN and panic wipe work offline.
8. **All strings from i18n files** (`am`, `om`, `en`, `ti`). Mark machine-written local text
   `needsNativeReview`. Never hard-code helpline numbers outside the content pack.
9. **Photos never leave the device** for Photo Shield: only the hash is sent. Under-18 path is guidance only.
10. **Accessibility is a requirement:** large touch targets, contrast, screen-reader labels, text scaling,
    simple-language mode.

## Commands

Stack: Next.js 16 (Turbopack), React 19, Tailwind 4, Serwist service worker, libsodium, Vitest, Playwright.

```
npm run dev            # dev server on :3000 (service worker disabled in dev)
npm run build          # next build (also builds the service worker at /sw.js: src/app/sw.js/route.ts)
npm run start          # production server on :3000
npm run typecheck      # tsc --noEmit
npm run lint           # eslint
npm test               # vitest unit tests (tests/unit)
npm run test:e2e       # Playwright privacy audits against the production build on :3100 (build first)
npm run gen:api        # regenerate src/lib/api/schema.d.ts from ../Backend/docs/openapi.json
npm run check:api      # fail if the generated types are stale
npm run sync:content   # rebuild public/content from ../Backend/data (templates, helplines, KB)
npm run check:content  # fail if public/content is stale
npm run check          # typecheck + lint + check:api + check:content + test
```

Backend for local work: `docker compose --profile dev up -d --wait api` in `../Backend` (API on
127.0.0.1:8001 here; `.env.local` sets `BACKEND_ORIGIN`). Not yet available: `parity` (needs backend
vectors) and `lighthouse` (slice F12).

Windows shells that leak Next variables from another project: run with
`env -u __NEXT_PRIVATE_STANDALONE_CONFIG -u __NEXT_PRIVATE_RUNTIME_TYPE -u __NEXT_PRIVATE_ORIGIN -u __NEXT_OPTIMIZE_FONTS -u NEXT_DEPLOYMENT_ID -u PORT NODE_ENV=development npm run dev`,
and install with `NODE_ENV=development npm install --include=dev`.

## Workflow

- Plan first for anything touching more than two files (plan mode, `docs/plan/`).
- One slice per prompt from `docs/INTEGRATION_PROMPTS.md`. Never change the home page
  (`src/app/page.tsx`, `src/components/home/*`). Other screens follow the home design language described
  in `docs/PROGRESS.md`. Add screens only where the plan found gaps.
- Tests per slice (unit, component, Playwright). Do not mark a slice done with failing tests.
- Update `docs/PROGRESS.md` and the API client after any backend change.

## Definition of done

- Typecheck, lint, unit and e2e tests pass; the offline test passes where relevant.
- Network audit: only same-origin calls; storage audit: nothing sensitive persisted (test provided).
- Parity tests pass (normalization, Stage 1, crypto interop with backend vectors).
- Accessibility check on touched screens; strings are in all four locale files (or flagged for review).

## When unsure

Ask one concise question or write the assumption in the plan. Do not invent legal text, hotline numbers or
platform report steps: they come from the backend content pack.
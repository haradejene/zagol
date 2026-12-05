# Knowledge base (AI_SPEC section 15)

Each `*.md` file (except this README) is one KB document with YAML front matter:
`id, title, language, source, last_updated, audience, verified_by, needs_native_review`.

- Initial English drafts, written 2026-12-04. **Not reviewed.** `verified_by: null` until a partner
  organisation (and the legal lead for legal points) signs off.
- Anything marked `TODO: verify` (contacts, legal points, platform menu paths) must be checked before
  launch. Do not add phone numbers, laws or platform steps that are not verified.
- Ingest with `make kb` (`python -m scripts.ingest_kb`); the assistant cites the `id`.

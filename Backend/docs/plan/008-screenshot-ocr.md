# 008: Screenshot OCR Fallback (`POST /api/v1/detect/screenshot`)

**Spec references:** `docs/SRS.md` (`FR-DET-1`, `FR-DET-10`), `docs/AI_SPEC.md` (§1, §7), `docs/BUILD_PROMPTS.md` (Prompt 8), `docs/PROGRESS.md` (S17), `CLAUDE.md` (hard rules 1–7).

## Context & Gaps Discovered

1. **Prerequisite slices not yet built:** Per `docs/PROGRESS.md`, `S7` (`normalize`, `langid`, `reasons`, `lexicon`, `rules`) is complete, while `S8` (Stage-1 classifier) and `S9` (`redaction.py`, `llm.py`, `stage2.py`, `fusion.py`, `templates.py`, `/detect/deep`) are still `todo`.
2. **Local Windows environment gaps:**
   - `tesseract` binary (`amh`, `tir`, `eng` traineddata) is not installed on this Windows host (it is configured in `Backend/Dockerfile` for Linux containers).
   - `Noto` fonts (`fonts-noto-core`) are not installed in `C:\Windows\Fonts` (`nyala.ttf` and `ebrima.ttf` are present).
   - `python-multipart` is not in `pyproject.toml` (required by FastAPI `UploadFile` / `Form` for `multipart/form-data`).
3. **`pytesseract` temp-file behavior:** `pytesseract.image_to_string()` writes `NamedTemporaryFile(prefix='tess_')` files to disk. To satisfy the strict in-memory requirement ("never written to disk or object storage"), OCR must invoke `tesseract stdin stdout -l amh+tir+eng` directly over pipes from an in-memory PNG `BytesIO` buffer.

## Proposed Implementation

1. **`app/ai/ocr.py` (in-memory validation, EXIF strip, zero-disk OCR):**
   - Validate payload size (max bytes), magic/container format (`PNG`, `JPEG`, `WEBP`), and pixel dimensions (min/max bounds, `Image.MAX_IMAGE_PIXELS` guard against decompression bombs).
   - Strip all EXIF / metadata by decoding into Pillow and re-encoding pixel data into a fresh `io.BytesIO` PNG buffer.
   - Run `tesseract stdin stdout -l amh+tir+eng` asynchronously via `asyncio.create_subprocess_exec` with timeout; never touch `tempfile` or S3/MinIO.
2. **Router endpoint (`POST /api/v1/detect/screenshot`):**
   - Accessible under Tier 1/0 (`TIER1_PREFIXES` `/api/v1/detect`, respecting `FR-REG-4`), rate-limited (`Depends(rate_limit(...))`).
   - Requires explicit `consent_send_image=true` (returns `403 consent_required` otherwise).
   - Returns `extracted_text` (+ `lang`/`script` hint) so she can confirm before analysis, and runs analysis (via `/detect/deep` once S9 lands, or an S7 `rules`/`langid`/`normalize` fallback adapter until S9 is built).
   - Logs zero content (`ocr`, `text`, `filename` dropped by `app/core/scrubber.py`).
3. **Tests (`tests/unit/ai/test_ocr.py`, `tests/privacy/flows.py`):**
   - Image validation rejections (bad magic bytes, unsupported format, oversize bytes, oversize dimensions, missing `consent_send_image=true`).
   - EXIF stripping verification.
   - Zero-disk-write verification (`tempfile` and storage clients untouched).
   - Synthetic Amharic, Tigrinya, and English images rendered with Noto fonts (or skipped with clear marker when `tesseract` / Noto fonts are absent locally, passing in Docker/CI).
   - Privacy canary flow confirming image bytes and extracted OCR text never appear in logs or HTTP error responses.

## Open Questions (Approval Needed Before Editing Code)

1. **Detection pipeline dependency (`S8`/`S9` not yet built):** Build `/api/v1/detect/screenshot` now using an adapter backed by the existing `S7` pipeline (`normalize` + `langid` + `apply_rules`) until `S8`/`S9` land, or implement `S8` & `S9` (`/detect/deep`) first?
2. **Upload transport (`python-multipart`):** Add pinned `python-multipart` to `Backend/pyproject.toml` so the endpoint accepts standard `multipart/form-data` (`UploadFile` + `Form`), or accept JSON base64?
3. **Local OCR verification without `tesseract` / Noto fonts on Windows:** Approve mocking `tesseract` subprocess in unit tests locally and gating the real Noto + `tesseract` integration test behind `shutil.which("tesseract")` (for Docker/CI), or pause until Tesseract OCR + Noto fonts are installed on this machine?

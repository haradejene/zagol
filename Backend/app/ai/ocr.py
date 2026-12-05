"""In-memory screenshot validation, EXIF stripping, and zero-disk Tesseract OCR (FR-DET-10).

Images are never written to disk, tempfiles, or object storage. Validation and EXIF stripping
happen in `io.BytesIO`, and Tesseract reads PNG bytes directly from `stdin` and writes UTF-8
text to `stdout`.
"""

from __future__ import annotations

import asyncio
import contextlib
import io
import time
from dataclasses import dataclass
from typing import Final, Protocol

from PIL import Image, ImageOps, UnidentifiedImageError

from app.core.errors import ProblemError
from app.core.logging import get_logger

log = get_logger(__name__)

OCR_LANGUAGES: Final = "amh+tir+eng"
ALLOWED_CONTENT_TYPES: Final = frozenset({"image/png", "image/jpeg", "image/webp"})
ALLOWED_FORMATS: Final = frozenset({"PNG", "JPEG", "WEBP"})
MIN_IMAGE_DIM: Final = 16
MAX_IMAGE_DIM: Final = 4096
MAX_IMAGE_PIXELS: Final = 16_000_000


@dataclass(frozen=True, slots=True)
class StrippedImage:
    """In-memory PNG buffer with all EXIF/metadata stripped."""

    png_bytes: bytes
    width: int
    height: int
    original_format: str


class OcrRunner(Protocol):
    async def extract_text(
        self, png_bytes: bytes, *, langs: str = OCR_LANGUAGES, timeout_s: float = 10.0
    ) -> str: ...


def validate_and_strip_image(
    raw: bytes,
    *,
    content_type: str | None,
    max_bytes: int,
) -> StrippedImage:
    """Validate type, byte size, and dimensions; strip EXIF/metadata; return clean PNG bytes."""
    if not raw:
        raise ProblemError(422, "invalid_image", detail="Uploaded image is empty.")
    if len(raw) > max_bytes:
        raise ProblemError(413, "payload_too_large", detail="Image exceeds maximum allowed size.")

    if content_type is not None:
        media_type = content_type.split(";", 1)[0].strip().lower()
        if media_type and media_type not in ALLOWED_CONTENT_TYPES:
            raise ProblemError(
                415,
                "unsupported_media_type",
                detail="Only PNG, JPEG, and WebP images are supported.",
            )

    prev_max_pixels = Image.MAX_IMAGE_PIXELS
    Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
    try:
        with Image.open(io.BytesIO(raw)) as img:
            fmt = (img.format or "").upper()
            if fmt not in ALLOWED_FORMATS:
                raise ProblemError(
                    415,
                    "unsupported_media_type",
                    detail="Image container format is not supported.",
                )
            width, height = img.size
            if (
                width < MIN_IMAGE_DIM
                or height < MIN_IMAGE_DIM
                or width > MAX_IMAGE_DIM
                or height > MAX_IMAGE_DIM
            ):
                raise ProblemError(
                    422,
                    "invalid_image_dimensions",
                    detail="Image dimensions are outside permitted bounds.",
                )

            oriented = ImageOps.exif_transpose(img)
            if oriented.mode in ("RGBA", "LA") or (
                oriented.mode == "P" and "transparency" in oriented.info
            ):
                rgba = oriented.convert("RGBA")
                clean = Image.new("RGB", rgba.size, (255, 255, 255))
                clean.paste(rgba, mask=rgba.getchannel("A"))
            else:
                rgb = oriented.convert("RGB")
                clean = Image.new("RGB", rgb.size)
                clean.paste(rgb)

            clean.info = {}
            out_buf = io.BytesIO()
            clean.save(out_buf, format="PNG")
            out_w, out_h = clean.size
            return StrippedImage(
                png_bytes=out_buf.getvalue(),
                width=out_w,
                height=out_h,
                original_format=fmt,
            )
    except ProblemError:
        raise
    except (Image.DecompressionBombError, MemoryError) as exc:
        raise ProblemError(
            422, "invalid_image_dimensions", detail="Image pixel count exceeds limit."
        ) from exc
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise ProblemError(422, "invalid_image", detail="Unreadable or corrupt image.") from exc
    finally:
        Image.MAX_IMAGE_PIXELS = prev_max_pixels


class TesseractOcrRunner:
    """Invokes `tesseract stdin stdout` so image bytes and OCR text never touch disk."""

    def __init__(self, cmd: str = "tesseract") -> None:
        self.cmd = cmd

    async def extract_text(
        self,
        png_bytes: bytes,
        *,
        langs: str = OCR_LANGUAGES,
        timeout_s: float = 10.0,
    ) -> str:
        t0 = time.monotonic()
        try:
            proc = await asyncio.create_subprocess_exec(
                self.cmd,
                "stdin",
                "stdout",
                "-l",
                langs,
                "--psm",
                "6",
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except FileNotFoundError as exc:
            log.error("ocr_unavailable", error_code="tesseract_missing")
            raise ProblemError(
                503, "ocr_unavailable", detail="OCR engine is not available."
            ) from exc

        try:
            stdout, _stderr = await asyncio.wait_for(
                proc.communicate(input=png_bytes), timeout=timeout_s
            )
        except TimeoutError as exc:
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
            await proc.wait()
            log.warning("ocr_timeout", duration_ms=round((time.monotonic() - t0) * 1000))
            raise ProblemError(504, "ocr_timeout", detail="OCR processing timed out.") from exc

        duration_ms = round((time.monotonic() - t0) * 1000)
        if proc.returncode != 0:
            log.error("ocr_failed", returncode=proc.returncode, duration_ms=duration_ms)
            raise ProblemError(502, "ocr_failed", detail="OCR processing failed.")

        log.info("ocr_completed", byte_len=len(png_bytes), duration_ms=duration_ms)
        return stdout.decode("utf-8", errors="replace").strip()

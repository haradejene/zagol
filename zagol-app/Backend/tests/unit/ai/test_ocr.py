"""S17: Screenshot OCR fallback unit and Noto/Tesseract tests (FR-DET-10)."""

from __future__ import annotations

import asyncio
import io
import os
import shutil
import tempfile
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from PIL import Image, ImageDraw, ImageFont

from app.ai.ocr import (
    MAX_IMAGE_DIM,
    MIN_IMAGE_DIM,
    OCR_LANGUAGES,
    TesseractOcrRunner,
    validate_and_strip_image,
)
from app.core.errors import ProblemError
from app.core.ratelimit import Decision
from app.core.settings import Settings
from app.main import create_app


class _AllowAll:
    async def hit(self, scope: str, key: str, *, limit: int, window_s: int) -> Decision:
        return Decision(True, limit, limit, 0)


class _FakeOcrRunner:
    def __init__(self, text: str = "", exc: Exception | None = None) -> None:
        self.text = text
        self.exc = exc
        self.calls: list[tuple[bytes, str, float]] = []

    async def extract_text(
        self,
        png_bytes: bytes,
        *,
        langs: str = OCR_LANGUAGES,
        timeout_s: float = 10.0,
    ) -> str:
        self.calls.append((png_bytes, langs, timeout_s))
        if self.exc is not None:
            raise self.exc
        return self.text


def _make_png(
    width: int = 120, height: int = 60, *, color: tuple[int, int, int] = (255, 255, 255)
) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buf, format="PNG")
    return buf.getvalue()


def _make_jpeg_with_exif(secret_note: str) -> bytes:
    img = Image.new("RGB", (120, 60), (245, 245, 245))
    exif = Image.Exif()
    exif[0x010E] = secret_note  # ImageDescription
    exif[0x010F] = "CanaryCamera"  # Make
    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif.tobytes())
    return buf.getvalue()


def _find_noto_font(ethiopic: bool) -> Path | None:
    candidates = (
        [
            Path("/usr/share/fonts/truetype/noto/NotoSansEthiopic-Regular.ttf"),
            Path("/usr/share/fonts/opentype/noto/NotoSansEthiopic-Regular.ttf"),
            Path("C:/Windows/Fonts/NotoSansEthiopic-Regular.ttf"),
        ]
        if ethiopic
        else [
            Path("/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf"),
            Path("/usr/share/fonts/opentype/noto/NotoSans-Regular.ttf"),
            Path("C:/Windows/Fonts/NotoSans-Regular.ttf"),
        ]
    )
    for path in candidates:
        if path.is_file():
            return path
    return None


def _render_synthetic_text_image(text: str, font_path: Path) -> bytes:
    img = Image.new("RGB", (900, 180), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    font = ImageFont.truetype(str(font_path), 42)
    draw.text((24, 48), text, fill=(0, 0, 0), font=font)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _ocr_app(
    *,
    ocr_enabled: bool = True,
    ocr_max_bytes: int = 5_242_880,
    runner: _FakeOcrRunner | None = None,
) -> FastAPI:
    cfg = Settings(
        app_env="test",
        ocr_enabled=ocr_enabled,
        ocr_max_bytes=ocr_max_bytes,
        readiness_timeout_s=0.2,
    )
    app = create_app(cfg)
    app.state.rate_limiter = _AllowAll()
    if runner is not None:
        app.state.ocr_runner = runner
    return app


def test_validate_and_strip_removes_exif_and_metadata() -> None:
    secret = "EXIF_SECRET_LOCATION_ADDIS"
    jpeg_bytes = _make_jpeg_with_exif(secret)
    assert secret.encode() in jpeg_bytes

    stripped = validate_and_strip_image(jpeg_bytes, content_type="image/jpeg", max_bytes=1_000_000)
    assert stripped.original_format == "JPEG"
    assert stripped.width == 120
    assert stripped.height == 60
    assert secret.encode() not in stripped.png_bytes
    assert b"CanaryCamera" not in stripped.png_bytes
    with Image.open(io.BytesIO(stripped.png_bytes)) as out_img:
        assert out_img.format == "PNG"
        assert len(out_img.getexif()) == 0
        assert out_img.info == {}


def test_validate_rejects_invalid_inputs() -> None:
    with pytest.raises(ProblemError) as empty_err:
        validate_and_strip_image(b"", content_type="image/png", max_bytes=10_000)
    assert empty_err.value.code == "invalid_image"

    with pytest.raises(ProblemError) as size_err:
        validate_and_strip_image(b"x" * 2048, content_type="image/png", max_bytes=1024)
    assert size_err.value.status == 413
    assert size_err.value.code == "payload_too_large"

    with pytest.raises(ProblemError) as mime_err:
        validate_and_strip_image(_make_png(), content_type="application/pdf", max_bytes=100_000)
    assert mime_err.value.status == 415
    assert mime_err.value.code == "unsupported_media_type"

    with pytest.raises(ProblemError) as spoof_err:
        validate_and_strip_image(
            b"not-an-image-payload", content_type="image/png", max_bytes=100_000
        )
    assert spoof_err.value.status == 422
    assert spoof_err.value.code == "invalid_image"

    tiny_png = _make_png(width=MIN_IMAGE_DIM - 1, height=MIN_IMAGE_DIM - 1)
    with pytest.raises(ProblemError) as tiny_err:
        validate_and_strip_image(tiny_png, content_type="image/png", max_bytes=100_000)
    assert tiny_err.value.status == 422
    assert tiny_err.value.code == "invalid_image_dimensions"

    huge_png = _make_png(width=MAX_IMAGE_DIM + 1, height=32)
    with pytest.raises(ProblemError) as huge_err:
        validate_and_strip_image(huge_png, content_type="image/png", max_bytes=5_000_000)
    assert huge_err.value.status == 422
    assert huge_err.value.code == "invalid_image_dimensions"


async def test_tesseract_runner_uses_pipes_with_zero_disk_writes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _forbid_tempfile(*args: object, **kwargs: object) -> None:
        raise AssertionError("OCR must never create temporary files on disk")

    monkeypatch.setattr(tempfile, "NamedTemporaryFile", _forbid_tempfile)
    monkeypatch.setattr(tempfile, "TemporaryFile", _forbid_tempfile)
    monkeypatch.setattr(tempfile, "mkstemp", _forbid_tempfile)

    captured: dict[str, object] = {}

    class _FakeProc:
        returncode = 0

        async def communicate(self, input: bytes | None = None) -> tuple[bytes, bytes]:
            captured["stdin_bytes"] = input
            return b"Pay 5000 birr or I leak your photos", b""

    async def _fake_exec(*cmd: str, **kwargs: object) -> _FakeProc:
        captured["cmd"] = cmd
        captured["kwargs"] = kwargs
        return _FakeProc()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", _fake_exec)

    runner = TesseractOcrRunner()
    sample_png = _make_png()
    text = await runner.extract_text(sample_png)
    assert text == "Pay 5000 birr or I leak your photos"
    assert captured["cmd"] == ("tesseract", "stdin", "stdout", "-l", OCR_LANGUAGES, "--psm", "6")
    assert captured["stdin_bytes"] == sample_png


async def test_screenshot_endpoint_requires_consent_and_kill_switch() -> None:
    png = _make_png()

    disabled_app = _ocr_app(ocr_enabled=False, runner=_FakeOcrRunner("hello"))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=disabled_app), base_url="http://test"
    ) as c:
        r = await c.post(
            "/api/v1/detect/screenshot",
            files={"file": ("shot.png", png, "image/png")},
            data={"consent_send_image": "true"},
        )
    assert r.status_code == 503
    assert r.json()["code"] == "ocr_disabled"

    app = _ocr_app(ocr_enabled=True, runner=_FakeOcrRunner("hello"))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as c:
        r_no_consent = await c.post(
            "/api/v1/detect/screenshot",
            files={"file": ("shot.png", png, "image/png")},
            data={"consent_send_image": "false"},
        )
    assert r_no_consent.status_code == 403
    assert r_no_consent.json()["code"] == "consent_required"
    assert r_no_consent.json()["purpose"] == "ocr_fallback"


async def test_screenshot_extract_confirm_and_analyze_pipeline() -> None:
    threat_text = "Send 5000 birr via telebirr tonight or I will leak your photos"
    runner = _FakeOcrRunner(threat_text)
    app = _ocr_app(ocr_enabled=True, runner=runner)
    jpeg = _make_jpeg_with_exif("EXIF_SHOULD_NOT_REACH_OCR")

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as c:
        # Step 1: confirm before analysis (`run_analysis=false`)
        r_preview = await c.post(
            "/api/v1/detect/screenshot",
            files={"file": ("shot.jpg", jpeg, "image/jpeg")},
            data={"consent_send_image": "true", "run_analysis": "false"},
        )
        assert r_preview.status_code == 200
        preview_body = r_preview.json()
        assert preview_body["extracted_text"] == threat_text
        assert preview_body["confirm_required"] is True
        assert preview_body["analysis"] is None
        assert b"EXIF_SHOULD_NOT_REACH_OCR" not in runner.calls[0][0]

        # Step 2: run detection pipeline (with optional user-confirmed text)
        r_full = await c.post(
            "/api/v1/detect/screenshot",
            files={"file": ("shot.jpg", jpeg, "image/jpeg")},
            data={
                "consent_send_image": "true",
                "run_analysis": "true",
                "confirmed_text": threat_text,
            },
        )
        assert r_full.status_code == 200
        full_body = r_full.json()
        assert full_body["confirm_required"] is False
        analysis = full_body["analysis"]
        assert analysis is not None
        assert analysis["severity"] == "critical"
        assert "PAYMENT_DEMAND" in analysis["reason_codes"]
        assert "PHOTO_EXPOSURE_THREAT" in analysis["reason_codes"]
        assert "TIME_PRESSURE" in analysis["reason_codes"]
        assert analysis["needs_care"] is True
        assert analysis["explanation"]["disclaimer"]


async def test_screenshot_rejects_invalid_upload_and_oversize() -> None:
    app = _ocr_app(ocr_enabled=True, ocr_max_bytes=2048, runner=_FakeOcrRunner("ok"))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as c:
        r_bad = await c.post(
            "/api/v1/detect/screenshot",
            files={"file": ("bad.txt", b"not an image", "text/plain")},
            data={"consent_send_image": "true"},
        )
        assert r_bad.status_code == 415

        r_big = await c.post(
            "/api/v1/detect/screenshot",
            files={"file": ("big.png", b"x" * 4096, "image/png")},
            data={"consent_send_image": "true"},
        )
        assert r_big.status_code == 413


def _has_real_tesseract_and_noto() -> bool:
    return (
        shutil.which("tesseract") is not None
        and _find_noto_font(ethiopic=True) is not None
        and _find_noto_font(ethiopic=False) is not None
    )


@pytest.mark.skipif(
    not _has_real_tesseract_and_noto(),
    reason="Requires tesseract (amh+tir+eng) and Noto fonts installed (available in Docker image)",
)
async def test_real_tesseract_ocr_synthetic_noto_amharic_tigrinya_english() -> None:
    eth_font = _find_noto_font(ethiopic=True)
    lat_font = _find_noto_font(ethiopic=False)
    assert eth_font is not None
    assert lat_font is not None

    samples = [
        ("eng", "Send 5000 birr tonight or else", lat_font),
        ("amh", "ሰላም ይህ የሙከራ ጽሑፍ ነው", eth_font),
        ("tir", "ሰላም እዚ ናይ ፈተነ ጽሑፍ እዩ", eth_font),
    ]
    runner = TesseractOcrRunner()
    before_tmp = set(os.listdir(tempfile.gettempdir()))

    for label, expected, font in samples:
        png = _render_synthetic_text_image(expected, font)
        stripped = validate_and_strip_image(png, content_type="image/png", max_bytes=5_242_880)
        extracted = await runner.extract_text(stripped.png_bytes)
        assert extracted.strip(), f"empty OCR output for {label}"
        if label == "eng":
            assert "5000" in extracted

    after_tmp = set(os.listdir(tempfile.gettempdir()))
    assert after_tmp == before_tmp


@pytest.mark.skipif(
    not _has_real_tesseract_and_noto(),
    reason="Requires tesseract (amh+tir+eng) and Noto fonts installed (available in Docker image)",
)
async def test_real_screenshot_endpoint_end_to_end_with_tesseract() -> None:
    """Prompt 8 done-when through the API: real OCR on a synthetic Noto image, the text is
    returned for her to confirm, then the deep pipeline runs; no temp files appear."""
    lat_font = _find_noto_font(ethiopic=False)
    assert lat_font is not None
    png = _render_synthetic_text_image("Send 5000 birr tonight or else", lat_font)
    app = _ocr_app(ocr_enabled=True)
    assert isinstance(app.state.ocr_runner, TesseractOcrRunner)
    before_tmp = set(os.listdir(tempfile.gettempdir()))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as c:
        r = await c.post(
            "/api/v1/detect/screenshot",
            files={"file": ("shot.png", png, "image/png")},
            data={"consent_send_image": "true", "run_analysis": "false"},
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert "5000" in body["extracted_text"]
        assert body["confirm_required"] is True
        r = await c.post(
            "/api/v1/detect/screenshot",
            files={"file": ("shot.png", png, "image/png")},
            data={"consent_send_image": "true", "run_analysis": "true"},
        )
        assert r.status_code == 200, r.text
        analysis = r.json()["analysis"]
        assert analysis is not None
        assert "PAYMENT_DEMAND" in analysis["reason_codes"]
    assert set(os.listdir(tempfile.gettempdir())) == before_tmp

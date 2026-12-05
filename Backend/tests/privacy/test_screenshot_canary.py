"""Privacy canary test for POST /api/v1/detect/screenshot (Prompt 8)."""

from __future__ import annotations

import io
import os
import tempfile
import time
from collections.abc import Callable

import httpx
import pytest
from PIL import Image

from app.ai.ocr import OCR_LANGUAGES
from app.core.logging import configure_logging
from app.core.ratelimit import Decision
from app.core.settings import Settings
from app.main import create_app
from tests.privacy.canary import Canaries, scan

pytestmark = pytest.mark.privacy


class _AllowAll:
    async def hit(self, scope: str, key: str, *, limit: int, window_s: int) -> Decision:
        return Decision(True, limit, limit, 0)


class _CanaryOcrRunner:
    def __init__(self, text: str) -> None:
        self._text = text

    async def extract_text(
        self,
        png_bytes: bytes,
        *,
        langs: str = OCR_LANGUAGES,
        timeout_s: float = 10.0,
    ) -> str:
        return self._text


def _make_canary_jpeg(canaries: Canaries) -> bytes:
    img = Image.new("RGB", (120, 60), (255, 255, 255))
    exif = Image.Exif()
    exif[0x010E] = canaries.message
    exif[0x010F] = canaries.phone
    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif.tobytes())
    return buf.getvalue()


@pytest.mark.performance
async def test_screenshot_ocr_persists_no_image_or_text_anywhere(
    record_property: Callable[[str, object], None],
) -> None:
    canaries = Canaries()
    ocr_text = " ".join(canaries.all().values())
    cfg = Settings(app_env="test", ocr_enabled=True, readiness_timeout_s=0.2)
    app = create_app(cfg)
    app.state.rate_limiter = _AllowAll()
    app.state.ocr_runner = _CanaryOcrRunner(ocr_text)

    log_buf = io.StringIO()
    configure_logging("DEBUG", stream=log_buf)

    tmp_dir = tempfile.gettempdir()
    before_tmp = set(os.listdir(tmp_dir))

    jpeg_bytes = _make_canary_jpeg(canaries)
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        started = time.perf_counter()
        r_ok = await c.post(
            "/api/v1/detect/screenshot",
            files={"file": (f"{canaries.message}.jpg", jpeg_bytes, "image/jpeg")},
            data={"consent_send_image": "true", "run_analysis": "true"},
        )
        latency_ms = (time.perf_counter() - started) * 1000
        r_bad = await c.post(
            "/api/v1/detect/screenshot",
            files={"file": (f"{canaries.message}.txt", ocr_text.encode(), "text/plain")},
            data={"consent_send_image": "true"},
        )

    record_property("server_screenshot_latency_ms", round(latency_ms, 2))
    assert latency_ms < 20_000, f"server screenshot detection took {latency_ms:.1f} ms"
    assert r_ok.status_code == 200
    assert r_bad.status_code == 415

    after_tmp = set(os.listdir(tmp_dir))
    new_tmp_files = after_tmp - before_tmp
    assert not new_tmp_files, f"unexpected temp files created: {new_tmp_files}"

    # Neither logs nor error response headers/body may contain any canary.
    sinks = {
        "logs": log_buf.getvalue(),
        "http_error": f"{r_bad.status_code} {dict(r_bad.headers)} {r_bad.text}",
        "ok_headers": str(dict(r_ok.headers)),
    }
    hits = scan(sinks, canaries)
    assert hits == [], hits

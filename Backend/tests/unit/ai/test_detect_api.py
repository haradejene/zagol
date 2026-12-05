"""S8: /api/v1/models/stage1/* and /api/v1/detect (anonymous, rules + Stage 1, no storage)."""

from __future__ import annotations

import base64
import gzip
import io
import json
import time
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from nacl.signing import SigningKey

from app.ai.stage1 import verify_manifest
from app.core.logging import configure_logging
from app.core.ratelimit import Decision
from app.core.settings import Settings
from app.main import create_app
from tests.unit.ai.stage1_helpers import build_tiny


class AllowAll:
    async def hit(self, scope: str, key: str, *, limit: int, window_s: int) -> Decision:
        return Decision(True, limit, limit, 0)


def _app(model_dir: Path, **kw: object) -> FastAPI:
    app = create_app(Settings(app_env="test", stage1_model_dir=str(model_dir), **kw))  # type: ignore[arg-type]
    app.state.rate_limiter = AllowAll()
    return app


async def _client(app: FastAPI) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


@pytest.fixture
def model_dir(tmp_path: Path) -> tuple[Path, SigningKey]:
    return tmp_path, build_tiny(tmp_path)


@pytest.mark.performance
async def test_detect_returns_detect_result(
    model_dir: tuple[Path, SigningKey], record_property: Callable[[str, object], None]
) -> None:
    async with await _client(_app(model_dir[0])) as c:
        text = "Pay me 5000 birr or I will POST your ph0t0s. You have 24 hours."
        started = time.perf_counter()
        r = await c.post("/api/v1/detect", json={"text": text})
        latency_ms = (time.perf_counter() - started) * 1000
    record_property("server_detect_latency_ms", round(latency_ms, 2))
    assert latency_ms < 10_000, f"server text detection took {latency_ms:.1f} ms"
    assert r.status_code == 200
    body = r.json()
    assert body["severity"] == "critical"
    assert 0.0 <= body["confidence"] <= 1.0
    assert isinstance(body["abstain"], bool)
    assert body["sources_used"] == ["rules", "stage1"]
    assert body["model_versions"]["stage1"] == "s1-test"
    assert {"PAYMENT_DEMAND", "PHOTO_EXPOSURE_THREAT"} <= set(body["reason_codes"])
    assert text not in r.text  # offsets only, never the text
    span = next(s for s in body["spans"] if s["reason_code"] == "PHOTO_EXPOSURE_THREAT")
    assert text[span["start"] : span["end"]] == "POST your ph0t0s"


async def test_benign_text_abstains_or_is_none(model_dir: tuple[Path, SigningKey]) -> None:
    async with await _client(_app(model_dir[0])) as c:
        body = (await c.post("/api/v1/detect", json={"text": "see you at lunch"})).json()
    assert body["reason_codes"] == []
    assert body["severity"] in ("none", "low", "medium")
    assert body["needs_care"] is False


async def test_detect_without_model_uses_rules_only(tmp_path: Path) -> None:
    async with await _client(_app(tmp_path / "absent")) as c:
        body = (await c.post("/api/v1/detect", json={"text": "I will kill you"})).json()
        assert body["sources_used"] == ["rules"]
        r = await c.get("/api/v1/models/stage1/manifest")
    assert r.status_code == 503
    assert r.json()["code"] == "stage1_unavailable"


async def test_prod_requires_pinned_key(model_dir: tuple[Path, SigningKey]) -> None:
    root, key = model_dir
    from app.ai.detect import load_bundle

    prod_like = Settings.model_construct(
        app_env="prod", stage1_model_dir=str(root), stage1_public_key=""
    )
    assert load_bundle(prod_like) is None
    pinned = Settings.model_construct(
        app_env="prod",
        stage1_model_dir=str(root),
        stage1_public_key=base64.b64encode(bytes(key.verify_key)).decode(),
    )
    assert load_bundle(pinned) is not None


async def test_manifest_and_latest_are_verifiable(model_dir: tuple[Path, SigningKey]) -> None:
    root, key = model_dir
    async with await _client(_app(root)) as c:
        m = (await c.get("/api/v1/models/stage1/manifest")).json()
        r = await c.get("/api/v1/models/stage1/latest", headers={"accept-encoding": "gzip"})
        etag = r.headers["etag"]
        again = await c.get("/api/v1/models/stage1/latest", headers={"if-none-match": etag})
        plain = await c.get("/api/v1/models/stage1/latest", headers={"accept-encoding": "identity"})
    verify_manifest(m["manifest"].encode(), m["signature"], bytes(key.verify_key))
    assert r.headers["content-encoding"] == "gzip"
    assert again.status_code == 304
    bundle = json.loads(plain.content)
    assert bundle == r.json()
    manifest = json.loads(bundle["manifest"])
    import hashlib

    for name, meta in manifest["files"].items():
        assert hashlib.sha256(bundle["files"][name].encode()).hexdigest() == meta["sha256"]
    assert len(gzip.compress(plain.content)) < 1_500_000


async def test_validation_and_no_content_in_logs(model_dir: tuple[Path, SigningKey]) -> None:
    logs = io.StringIO()
    app = _app(model_dir[0])
    configure_logging("DEBUG", stream=logs)
    secret = "ZGSECRET-detect-content-7f3a"
    async with await _client(app) as c:
        assert (await c.post("/api/v1/detect", json={"text": ""})).status_code == 422
        assert (await c.post("/api/v1/detect", json={"text": "x" * 5001})).status_code == 422
        assert (await c.post("/api/v1/detect", json={"text": secret, "x": 1})).status_code == 422
        ok = await c.post("/api/v1/detect", json={"text": f"I will kill you {secret}"})
    assert ok.status_code == 200
    out = logs.getvalue()
    assert "detect" in out
    assert secret not in out
    assert "kill" not in out

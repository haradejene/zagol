"""BP 9 endpoints: /detect/pileon, /ai/extract, /ai/summarize-safe, /danger/assess.

- pile-on clusters near-duplicates, ranks threats first, caps at 500, stores nothing;
- danger `urgent` returns the Danger Protocol template without any LLM call;
- extractor output is always marked as a suggestion; consent is required;
- the "read it for me" summary is composed from templates only (no message text, no PII).
All inputs are synthetic.
"""

from __future__ import annotations

import io
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

from app.ai.llm import FakeClient, LLMGateway
from app.ai.pileon import hamming, simhash
from app.core.i18n import TemplateCatalog
from app.core.logging import configure_logging
from app.core.ratelimit import Decision
from app.core.settings import Settings
from app.main import create_app
from tests.unit.ai.stage1_helpers import build_tiny


class _AllowAll:
    async def hit(self, scope: str, key: str, *, limit: int, window_s: int) -> Decision:
        return Decision(True, limit, limit, 0)


def _app(model_dir: Path, client: FakeClient | None = None) -> FastAPI:
    app = create_app(Settings(app_env="test", stage1_model_dir=str(model_dir)))
    app.state.rate_limiter = _AllowAll()
    if client is not None:
        app.state.llm = LLMGateway(client, enabled=True, timeout_s=0.5)
    return app


def _client(app: FastAPI) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


@pytest.fixture
def model_dir(tmp_path: Path) -> Path:
    build_tiny(tmp_path)
    return tmp_path


# ---------------------------------------------------------------- pile-on


def test_simhash_near_duplicates_are_close_and_different_texts_far() -> None:
    from app.ai.normalize import normalize

    a = simhash(normalize("You are a worthless liar and everyone knows it").norm)
    b = simhash(normalize("you are a worthless liar and everyone knows it!!").norm)
    c = simhash(normalize("Congratulations on the new job, see you at the party").norm)
    assert hamming(a, b) <= 3
    assert hamming(a, c) > 3


async def test_pileon_clusters_and_ranks_threats_first(tmp_path: Path) -> None:
    # Rules only (no Stage-1 artifact): the tiny test model has random weights.
    spam = "you are a worthless liar and everyone knows it"
    comments = (
        ["Congratulations on the new job, see you at the party"] * 2
        + [spam, spam.upper(), spam + "!!", "You are a worthless liar, and everyone knows it."]
        + ["I will kill you, I know where you live"] * 2
        + ["Nice picture of the mountains"]
    )
    async with _client(_app(tmp_path / "no-model")) as c:
        r = await c.post("/api/v1/detect/pileon", json={"comments": comments, "top_n": 10})
    body = r.json()
    assert r.status_code == 200
    assert body["total"] == 9
    sizes = sorted(cl["count"] for cl in body["clusters"])
    assert sizes == [1, 2, 2, 4]
    first = body["clusters"][0]
    assert first["severity"] in ("high", "critical")
    assert "threat" in first["categories"]
    assert body["clusters"][-1]["severity"] == "none"
    assert body["threats"] == 2
    assert body["summary"] == "9 comments, 8 near-identical, 2 contain threats."


async def test_pileon_redacts_representatives_and_caps_input(model_dir: Path) -> None:
    async with _client(_app(model_dir)) as c:
        r = await c.post(
            "/api/v1/detect/pileon",
            json={"comments": ["Call me at 0911 223 344 or zg@example.com, I will kill you"]},
        )
        rep = r.json()["clusters"][0]["rep_redacted_text"]
        assert "0911" not in rep
        assert "zg@example.com" not in rep
        too_many = await c.post("/api/v1/detect/pileon", json={"comments": ["x"] * 501})
        assert too_many.status_code == 422
        ok = await c.post("/api/v1/detect/pileon", json={"comments": ["hello"] * 500})
        assert ok.status_code == 200


# ---------------------------------------------------------------- danger


URGENT = "I know where you live. I'm going to hurt you."


async def test_urgent_returns_protocol_without_any_llm_call(model_dir: Path) -> None:
    fake = FakeClient()
    app = _app(model_dir, fake)
    async with _client(app) as c:
        r = await c.post("/api/v1/danger/assess", json={"text": URGENT, "consent": True})
    body = r.json()
    assert body["level"] == "urgent"
    assert body["used_llm"] is False
    assert fake.recorded_calls == []  # urgent never waits for the LLM
    assert body["auto_contacted"] is False
    assert body["suggest_circle_alert"] is True
    catalog = TemplateCatalog()
    p = body["protocol"]
    assert p["danger_protocol"] == catalog.get("detect", "danger_protocol", "en").text
    assert p["helplines"] == catalog.get("detect", "helplines", "en").text
    assert p["trusted_person"] == catalog.get("danger", "trusted_person", "en").text
    assert p["self_harm_support"] is None


async def test_self_harm_includes_support_template(model_dir: Path) -> None:
    async with _client(_app(model_dir)) as c:
        body = (await c.post("/api/v1/danger/assess", json={"text": "go die"})).json()
    assert body["level"] == "urgent"
    assert body["protocol"]["self_harm_support"] == (
        TemplateCatalog().get("danger", "self_harm_support", "en").text
    )


async def test_non_urgent_uses_llm_only_with_consent(model_dir: Path) -> None:
    fake = FakeClient()
    async with _client(_app(model_dir, fake)) as c:
        no = (await c.post("/api/v1/danger/assess", json={"text": "see you at lunch"})).json()
        assert no["level"] == "none"
        assert fake.recorded_calls == []
        yes = await c.post("/api/v1/danger/assess", json={"text": "see you", "consent": True})
    assert yes.status_code == 200
    assert len(fake.recorded_calls) == 1
    assert "see you" in fake.recorded_calls[0].user  # redacted copy of a benign synthetic text


# ---------------------------------------------------------------- extract + summarize

SEXTORTION = (
    "Pay me 5000 birr or I will post your photos on Telegram, you have 24 hours. "
    "Contact @synthetic_sender or 0911 223 344. Sent 12/03/2026 21:30"
)


async def test_extract_requires_consent_and_is_a_suggestion(model_dir: Path) -> None:
    fake = FakeClient()
    async with _client(_app(model_dir, fake)) as c:
        denied = await c.post("/api/v1/ai/extract", json={"text": SEXTORTION})
        assert denied.status_code == 403
        assert denied.json()["code"] == "consent_required"
        r = await c.post("/api/v1/ai/extract", json={"text": SEXTORTION, "consent": True})
    body = r.json()
    assert body["suggestion"] is True
    assert body["notice"] == TemplateCatalog().get("summary", "extract_notice", "en").text
    assert body["platform_guess"] == "telegram"
    assert body["sender_handle"] == "@synthetic_sender"
    assert body["amounts"] == ["5000 birr"]
    assert body["deadlines"] == ["you have 24 hours"]
    assert body["threat_summary_key"] == "sextortion_payment_deadline"
    assert "12/03/2026" in body["timestamps_found"]
    # C6: the LLM only ever sees redacted text.
    for call in fake.recorded_calls:
        assert "@synthetic_sender" not in call.user
        assert "0911 223 344" not in call.user


async def test_summarize_safe_is_built_from_templates_only(model_dir: Path) -> None:
    graphic = "ZGGRAPHIC-unique-marker"
    text = f"{SEXTORTION} {graphic}"
    async with _client(_app(model_dir, FakeClient())) as c:
        assert (await c.post("/api/v1/ai/summarize-safe", json={"text": text})).status_code == 403
        r = await c.post("/api/v1/ai/summarize-safe", json={"text": text, "consent": True})
    body = r.json()
    catalog = TemplateCatalog()
    allowed = {catalog.get("summary", k, "en").text for k in ("intro", "none", "quote")}
    allowed |= {catalog.get("summary", f"code.{c}", "en").text
                for c in ("PAYMENT_DEMAND", "PHOTO_EXPOSURE_THREAT", "TIME_PRESSURE")}  # fmt: skip
    templated = [s for s in body["sentences"] if s in allowed]
    rest = [s for s in body["sentences"] if s not in allowed]
    assert len(templated) >= 4
    assert rest == [
        catalog.get("summary", "amounts", "en", amounts="5000 birr").text,
        catalog.get("summary", "deadlines", "en", deadlines="you have 24 hours").text,
    ]
    for leak in (graphic, "@synthetic_sender", "0911", "photos on Telegram"):
        assert leak not in body["summary"]


async def test_no_content_in_logs_for_new_endpoints(model_dir: Path) -> None:
    logs = io.StringIO()
    app = _app(model_dir, FakeClient())
    configure_logging("DEBUG", stream=logs)
    marker = "ZGSECRET-bp9-content"
    async with _client(app) as c:
        await c.post("/api/v1/detect/pileon", json={"comments": [f"I will kill you {marker}"]})
        for path in ("/api/v1/ai/extract", "/api/v1/ai/summarize-safe", "/api/v1/danger/assess"):
            await c.post(path, json={"text": f"{URGENT} {marker}", "consent": True})
    out = logs.getvalue()
    for event in ("detect_pileon", "ai_extract", "ai_summarize_safe", "danger_assess"):
        assert event in out
    assert marker not in out
    assert "urgent" not in out  # the danger level is never logged

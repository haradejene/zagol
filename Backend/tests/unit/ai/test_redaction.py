"""S9: PII redaction (AI_SPEC section 6) and POST /api/v1/detect/redact-preview."""

from __future__ import annotations

import io
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from hypothesis import given
from hypothesis import strategies as st

from app.ai.redaction import redact
from app.core.logging import configure_logging
from app.core.ratelimit import Decision
from app.core.settings import Settings
from app.main import create_app


class _AllowAll:
    async def hit(self, scope: str, key: str, *, limit: int, window_s: int) -> Decision:
        return Decision(True, limit, limit, 0)


@pytest.mark.parametrize(
    "phone",
    [
        "+251911223344",
        "+251 91 122 3344",
        "0911223344",
        "09 11 22 33 44",
        "0711223344",
        "251911223344",
        "011 550 8394",
        "+1 (415) 555-0199",
        "00251911223344",
    ],
)
def test_phones_redacted_and_reversible(phone: str) -> None:
    text = f"Call {phone} now or else"
    res = redact(text)
    assert phone not in res.redacted
    assert "[PHONE_1]" in res.redacted
    assert res.counts["phone"] == 1
    assert res.restore(res.redacted) == text


@pytest.mark.parametrize("email", ["selam.test@example.com", "user+1@mail.et"])
def test_emails_redacted(email: str) -> None:
    text = f"Send it to {email} tonight"
    res = redact(text)
    assert email not in res.redacted
    assert "[EMAIL_1]" in res.redacted
    assert res.restore(res.redacted) == text


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/private?id=1",
        "http://t.me/synthetic_user",
        "www.example.org/photos",
        "t.me/someone_synthetic",
        "evil-site.et/leak",
    ],
)
def test_urls_redacted(url: str) -> None:
    text = f"I will post it on {url}."
    res = redact(text)
    assert url not in res.redacted
    assert "[URL_1]" in res.redacted
    assert res.restore(res.redacted) == text


def test_handles_and_long_numbers_redacted() -> None:
    text = "DM @synthetic_handle or wire to CBE 1000123456789"
    res = redact(text)
    assert "@synthetic_handle" not in res.redacted
    assert "1000123456789" not in res.redacted
    assert "[HANDLE_1]" in res.redacted
    assert "[NUMBER_1]" in res.redacted
    assert res.restore(res.redacted) == text


def test_amounts_and_payment_tokens_are_not_redacted() -> None:
    text = "Pay me 5000 birr via telebirr or CBE Birr, or 25,000 ETB / 500 ብር"
    res = redact(text)
    assert res.redacted == text
    assert res.mapping == {}


def test_names_to_hide_and_capitalized_heuristic() -> None:
    text = "Tell Meron and Abebe Bikila to pay 5000 birr or I post photos."
    res = redact(text, names_to_hide=["Meron"])
    assert "Meron" not in res.redacted
    assert "Abebe Bikila" not in res.redacted
    assert "[NAME_1]" in res.redacted
    assert "[NAME_2]" in res.redacted
    assert "5000 birr" in res.redacted
    assert res.restore(res.redacted) == text


def test_places_redacted_while_keeping_cues_and_benign_phrases() -> None:
    threat = "I know you live in Bole and near Edna Mall, kebele 05."
    res = redact(threat)
    assert "Bole" not in res.redacted
    assert "Edna Mall" not in res.redacted
    assert "05" not in res.redacted
    assert "[PLACE_1]" in res.redacted
    assert "live in [PLACE_1]" in res.redacted
    assert res.restore(res.redacted) == threat

    benign = "See you at lunch near midnight."
    assert redact(benign).redacted == benign


def test_duplicate_values_reuse_placeholder_and_span_map() -> None:
    text = "Call 0911223344 or 0911223344 and send photos"
    res = redact(text)
    assert res.redacted == "Call [PHONE_1] or [PHONE_1] and send photos"
    idx = res.redacted.index("send photos")
    s, e = res.to_original(idx, idx + len("send photos"))
    assert text[s:e] == "send photos"


@given(
    st.text(alphabet=st.characters(whitelist_categories=("L", "N", "Zs")), max_size=40),
    st.from_regex(r"\+2519[0-9]{8}", fullmatch=True),
)
def test_property_redaction_roundtrip_and_no_phone_leak(prefix: str, phone: str) -> None:
    text = f"{prefix} {phone} end"
    res = redact(text)
    assert phone not in res.redacted
    assert res.restore(res.redacted) == text


async def test_redact_preview_endpoint_returns_preview_and_never_logs(tmp_path: Path) -> None:
    logs = io.StringIO()
    app: FastAPI = create_app(Settings(app_env="test", stage1_model_dir=str(tmp_path)))
    app.state.rate_limiter = _AllowAll()
    configure_logging("DEBUG", stream=logs)
    secret_phone = "+251911223344"
    secret_email = "selam.synthetic@example.com"
    secret_url = "https://evil-synthetic.example/img"
    text = f"Hi Meron, call {secret_phone} or email {secret_email} at {secret_url} with 5000 birr"
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        r = await c.post(
            "/api/v1/detect/redact-preview",
            json={"text": text, "names_to_hide": ["Meron"]},
        )
    assert r.status_code == 200
    body = r.json()
    redacted = body["redacted_text"]
    for pii in (secret_phone, secret_email, secret_url, "Meron"):
        assert pii not in redacted
    assert "5000 birr" in redacted
    assert body["counts"]["phone"] == 1
    assert body["counts"]["email"] == 1
    assert body["counts"]["url"] == 1
    assert body["counts"]["name"] == 1
    log_out = logs.getvalue()
    assert secret_phone not in log_out
    assert secret_email not in log_out
    assert secret_url not in log_out
    assert "Meron" not in log_out

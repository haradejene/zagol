"""S2: the log scrubber removes planted phone/email/URL/IP/handle strings and content keys."""

from __future__ import annotations

import io
import json
import logging

import pytest
import structlog
from hypothesis import given
from hypothesis import strategies as st

from app.core.logging import configure_logging
from app.core.scrubber import key_action, scrub_text

PHONES = ["+251911223344", "+251 91 122 3344", "0911223344", "09 11 22 33 44", "0711223344",
          "251911223344", "+1 (415) 555-0199", "00251911223344"]  # fmt: skip
EMAILS = ["selam.test@example.com", "a+b@mail.example.org"]
URLS = ["https://example.com/private?id=1", "http://t.me/x", "www.example.com/a", "t.me/somebody"]


def _lines(buf: io.StringIO) -> list[dict[str, object]]:
    return [json.loads(line) for line in buf.getvalue().splitlines() if line.strip()]


@pytest.mark.parametrize("value", PHONES)
def test_phones_scrubbed(value: str) -> None:
    out = scrub_text(f"call {value} now")
    assert "[phone]" in out
    assert value not in out


@pytest.mark.parametrize("value", EMAILS)
def test_emails_scrubbed(value: str) -> None:
    assert scrub_text(f"mail {value}.") == "mail [email]."


@pytest.mark.parametrize("value", URLS)
def test_urls_scrubbed(value: str) -> None:
    assert value not in scrub_text(f"see {value}")


def test_ip_and_handle_scrubbed() -> None:
    out = scrub_text("from 196.188.12.7 by @selam_test")
    assert out == "from [ip] by [handle]"


@pytest.mark.parametrize(
    "safe",
    ["2026-12-04T09:30:00Z", "0193a1b2-7c3d-7e4f-8a9b-123456789012", "took 1234 ms",
     "size=104857600", "version 1.2.3"],
)  # fmt: skip
def test_ids_timestamps_and_numbers_survive(safe: str) -> None:
    assert scrub_text(safe) == safe


@given(st.from_regex(r"\+2519[0-9]{8}", fullmatch=True), st.text(alphabet="abc ", max_size=10))
def test_property_any_ethiopian_mobile_is_scrubbed(phone: str, pad: str) -> None:
    assert phone not in scrub_text(f"{pad} {phone} {pad}")


@pytest.mark.parametrize(
    ("key", "action"),
    [("body", "drop"), ("message_text", "drop"), ("prompt", "drop"), ("filename", "drop"),
     ("userEmail", "hash"), ("client_ip", "hash"), ("access-token", "hash"), ("phone", "hash"),
     ("zip", None), ("request_id", None), ("event", None), ("size_bytes", None)],
)  # fmt: skip
def test_key_actions(key: str, action: str | None) -> None:
    assert key_action(key) == action


def test_pipeline_end_to_end_structlog_and_stdlib() -> None:
    buf = io.StringIO()
    configure_logging("DEBUG", stream=buf)
    log = structlog.stdlib.get_logger("t")
    log.info(
        "user +251911223344 wrote selam@example.com see https://evil.example/x",
        text="SECRET-BODY",
        body={"a": 1},
        email="selam@example.com",
        ip="196.188.1.1",
        note="reach me at 0911223344",
        size_bytes=42,
    )
    logging.getLogger("thirdparty").warning("client 196.188.1.1 sent +251911223344")
    out = buf.getvalue()
    for planted in ("251911223344", "0911223344", "selam@example.com", "evil.example",
                    "196.188.1.1", "SECRET-BODY"):  # fmt: skip
        assert planted not in out, planted
    first, second = _lines(buf)
    assert first["text"] == "[dropped]"
    assert first["body"] == "[dropped]"
    assert str(first["email"]).startswith("[h:")
    assert first["size_bytes"] == 42
    assert "[ip]" in str(second["event"])
    assert "[phone]" in str(second["event"])


def test_exceptions_reduced_to_type_only() -> None:
    buf = io.StringIO()
    configure_logging("DEBUG", stream=buf)
    try:
        raise ValueError("CONTENT selam@example.com")
    except ValueError:
        structlog.stdlib.get_logger("t").exception("boom")
        logging.getLogger("lib").exception("lib boom")
    out = buf.getvalue()
    assert "CONTENT" not in out
    assert "Traceback" not in out
    assert all(line["exc_type"] == "ValueError" for line in _lines(buf))


def test_uvicorn_access_log_disabled() -> None:
    configure_logging("DEBUG", stream=io.StringIO())
    assert logging.getLogger("uvicorn.access").disabled

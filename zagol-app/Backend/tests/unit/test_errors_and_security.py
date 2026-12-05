"""S2: problem+json errors, no stack traces or input echoes, security headers, body limits."""

from __future__ import annotations

import io
from collections.abc import AsyncIterator

import httpx
import pytest
from fastapi import FastAPI
from pydantic import BaseModel

from app.core.errors import PROBLEM_JSON, ProblemError

CANARY = "ZGCANARY-errors-0001"


class Note(BaseModel):
    count: int


@pytest.fixture
def routed(app: FastAPI) -> FastAPI:
    @app.get("/t/problem")
    async def problem() -> None:
        raise ProblemError(409, "case_conflict", detail="Sequence already taken.")

    @app.get("/t/crash")
    async def crash() -> None:
        raise RuntimeError(f"secret {CANARY} /home/app/x.py")

    @app.post("/t/validate")
    async def validate(note: Note) -> dict[str, int]:
        return {"count": note.count}

    @app.post("/t/echo-size")
    async def size(body: dict[str, str]) -> dict[str, int]:
        return {"n": len(body)}

    return app


def assert_problem(r: httpx.Response, status: int, code: str) -> dict[str, object]:
    assert r.status_code == status
    assert r.headers["content-type"].startswith(PROBLEM_JSON)
    body: dict[str, object] = r.json()
    assert body["status"] == status
    assert body["code"] == code
    assert body["type"] == f"urn:zagol:problem:{code}"
    assert body["title"]
    assert body["request_id"] == r.headers["x-request-id"]
    return body


async def test_problem_error(routed: FastAPI, client: httpx.AsyncClient) -> None:
    body = assert_problem(await client.get("/t/problem"), 409, "case_conflict")
    assert body["detail"] == "Sequence already taken."


async def test_unhandled_is_500_without_trace(
    routed: FastAPI, client: httpx.AsyncClient, log_stream: io.StringIO
) -> None:
    r = await client.get("/t/crash")
    body = assert_problem(r, 500, "internal_error")
    assert CANARY not in r.text
    assert "Traceback" not in r.text
    assert "RuntimeError" not in r.text
    assert set(body) == {"type", "title", "status", "code", "request_id"}
    logs = log_stream.getvalue()
    assert CANARY not in logs
    assert "Traceback" not in logs
    assert '"exc_type": "RuntimeError"' in logs


async def test_validation_error_never_echoes_input(
    routed: FastAPI, client: httpx.AsyncClient
) -> None:
    r = await client.post("/t/validate", json={"count": CANARY})
    body = assert_problem(r, 422, "validation_error")
    assert CANARY not in r.text
    assert body["errors"] == [{"loc": ["body", "count"], "type": "int_parsing"}]


async def test_malformed_json_is_problem(routed: FastAPI, client: httpx.AsyncClient) -> None:
    r = await client.post(
        "/t/validate", content=f'{{"count": "{CANARY}', headers={"content-type": "application/json"}
    )
    assert_problem(r, 422, "validation_error")
    assert CANARY not in r.text


async def test_404_and_405_are_problems(client: httpx.AsyncClient) -> None:
    assert_problem(await client.get(f"/nope/{CANARY}"), 404, "not_found")
    assert_problem(await client.delete("/healthz"), 405, "method_not_allowed")


async def test_body_limit_by_content_length(routed: FastAPI, client: httpx.AsyncClient) -> None:
    r = await client.post("/t/echo-size", json={"a": "x" * 5000})
    assert_problem(r, 413, "payload_too_large")


async def test_body_limit_when_streamed(routed: FastAPI, client: httpx.AsyncClient) -> None:
    async def chunks() -> AsyncIterator[bytes]:
        yield b'{"a": "'
        for _ in range(10):
            yield b"x" * 500
        yield b'"}'

    r = await client.post(
        "/t/echo-size", content=chunks(), headers={"content-type": "application/json"}
    )
    assert_problem(r, 413, "payload_too_large")


async def test_security_headers_on_success_and_error(client: httpx.AsyncClient) -> None:
    for r in (await client.get("/healthz"), await client.get("/missing")):
        h = r.headers
        assert h["x-content-type-options"] == "nosniff"
        assert h["x-frame-options"] == "DENY"
        assert h["referrer-policy"] == "no-referrer"
        assert "default-src 'none'" in h["content-security-policy"]
        assert h["cache-control"] == "no-store"
        assert "server" not in h
        assert "strict-transport-security" not in h  # only in prod


async def test_request_id_accepts_safe_and_replaces_unsafe(client: httpx.AsyncClient) -> None:
    good = "0193a1b2-7c3d-7e4f-8a9b-123456789012"
    assert (await client.get("/healthz", headers={"x-request-id": good})).headers[
        "x-request-id"
    ] == good
    for smuggled in ("<script>+251911223344", "ZGCANARY-free-text-value", good.upper()):
        rid = (await client.get("/healthz", headers={"x-request-id": smuggled})).headers
        assert rid["x-request-id"] != smuggled
        assert len(rid["x-request-id"]) == 36


async def test_cors_allowlist(client: httpx.AsyncClient) -> None:
    pre = {"access-control-request-method": "POST"}
    ok = await client.options("/healthz", headers={"origin": "https://app.zagol.test", **pre})
    assert ok.headers["access-control-allow-origin"] == "https://app.zagol.test"
    assert ok.headers["access-control-allow-credentials"] == "true"
    evil = await client.options("/healthz", headers={"origin": "https://evil.test", **pre})
    assert "access-control-allow-origin" not in evil.headers


async def test_trusted_proxy_handling(app: FastAPI) -> None:
    seen: list[str] = []

    @app.get("/t/ip")
    async def ip(request: __import__("fastapi").Request) -> dict[str, bool]:
        seen.append(request.client.host if request.client else "")
        return {"ok": True}

    xff = {"x-forwarded-for": "203.0.113.9"}
    for client_ip in ("127.0.0.1", "10.9.9.9"):
        transport = httpx.ASGITransport(app=app, client=(client_ip, 1234))
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            await c.get("/t/ip", headers=xff)
    assert seen == ["203.0.113.9", "10.9.9.9"]  # only the trusted proxy's XFF is honoured


async def test_small_streamed_body_passes(routed: FastAPI, client: httpx.AsyncClient) -> None:
    async def chunks() -> AsyncIterator[bytes]:
        yield b'{"a": '
        yield b'"b"}'

    r = await client.post(
        "/t/echo-size", content=chunks(), headers={"content-type": "application/json"}
    )
    assert r.status_code == 200
    assert r.json() == {"n": 1}

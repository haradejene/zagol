"""Privacy canary suite (`make canary`). Sinks so far: logs and HTTP responses (S2).

Later slices add sinks (pg_dump, Redis keys/values, MinIO objects, arq payloads, tmp dir).
"""

from __future__ import annotations

import io

import httpx
import pytest
import structlog
from fastapi import FastAPI
from pydantic import BaseModel

from app.core.ratelimit import Decision
from tests.privacy.canary import Canaries, scan
from tests.privacy.flows import FLOWS

pytestmark = pytest.mark.privacy


class _AllowAll:
    async def hit(self, scope: str, key: str, *, limit: int, window_s: int) -> Decision:
        return Decision(True, limit, limit, 0)


class _Count(BaseModel):
    count: int


def _install_canary_routes(app: FastAPI, *, leaky: bool) -> None:
    log = structlog.stdlib.get_logger("canary")

    @app.post("/__canary/validate")
    async def validate(body: _Count) -> dict[str, int]:
        return {"count": body.count}

    @app.post("/__canary/crash")
    async def crash(body: dict[str, str]) -> None:
        raise RuntimeError(body["text"])

    @app.post("/__canary/log")
    async def log_it(body: dict[str, str]) -> dict[str, bool]:
        # Allowed shape: content under content/identifier keys, PII inside the message.
        log.info(
            f"received from {body['phone']} {body['email']} {body['url']} {body['handle']}",
            text=body["message"],
            content=body["geez"],
            phone=body["phone"],
        )
        if leaky:  # self-test: content under a key the scrubber does not know
            log.info("leak", note=body["message"])
        return {"ok": True}


async def _run(app: FastAPI, canaries: Canaries) -> dict[str, str]:
    logs = io.StringIO()
    from app.core.logging import configure_logging

    configure_logging("DEBUG", stream=logs)
    if not hasattr(app.state, "rate_limiter"):  # lifespan does not run under ASGITransport
        app.state.rate_limiter = _AllowAll()
    responses: list[httpx.Response] = []
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        for flow in FLOWS:
            responses.extend(await flow.run(c, canaries))
    http = "\n".join(f"{r.status_code} {dict(r.headers)} {r.text}" for r in responses)
    return {"logs": logs.getvalue(), "http": http}


async def test_no_canary_in_any_sink(app: FastAPI) -> None:
    _install_canary_routes(app, leaky=False)
    canaries = Canaries()
    sinks = await _run(app, canaries)
    assert sinks["logs"], "no logs captured: the canary would be blind"
    hits = scan(sinks, canaries)
    assert hits == [], hits


async def test_scanner_self_test_catches_a_leak(app: FastAPI) -> None:
    _install_canary_routes(app, leaky=True)
    canaries = Canaries()
    hits = scan(await _run(app, canaries), canaries)
    assert any(h.sink == "logs" and h.needle == "message" for h in hits)


def test_needles_cover_encodings() -> None:
    k = Canaries()
    n = k.needles()
    assert {"message", "message:b64", "message:hex", "message:url", "phone:lower"} <= set(n)
    assert scan({"x": f"blob {n['message:b64']} end"}, k)

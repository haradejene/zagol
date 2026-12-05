"""HTTP edge security: request ids, security headers, body size limits, CORS, trusted proxies.

All middlewares are pure ASGI (no BaseHTTPMiddleware), so streaming and contextvars behave.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Mapping, Sequence
from typing import Final

import structlog
from fastapi import FastAPI
from starlette.datastructures import MutableHeaders
from starlette.middleware.cors import CORSMiddleware
from starlette.types import ASGIApp, Message, Receive, Scope, Send
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from app.core.errors import ErrorBoundaryMiddleware, problem_response
from app.core.settings import Settings

REQUEST_ID_HEADER: Final = "x-request-id"
# Only a canonical UUID is accepted: anything freer could smuggle content into every log line.
_SAFE_RID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")

_BASE_HEADERS: Final = {
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "no-referrer",
    "cross-origin-opener-policy": "same-origin",
    "cross-origin-resource-policy": "same-site",
    "permissions-policy": "camera=(), microphone=(), geolocation=(), interest-cohort=()",
}
_API_CSP: Final = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'"
_HSTS: Final = "max-age=63072000; includeSubDomains"
_DOCS_PATHS: Final = ("/docs", "/openapi.json")


class RequestIdMiddleware:
    """Accept an inbound X-Request-ID only if it is a lowercase UUID, else mint one; log it."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        inbound = dict(scope["headers"]).get(REQUEST_ID_HEADER.encode(), b"").decode("latin-1")
        rid = inbound if _SAFE_RID.match(inbound) else str(uuid.uuid4())
        scope.setdefault("state", {})["request_id"] = rid

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)[REQUEST_ID_HEADER] = rid
            await send(message)

        with structlog.contextvars.bound_contextvars(request_id=rid):
            await self.app(scope, receive, send_wrapper)


class SecurityHeadersMiddleware:
    """Set hardening headers on every response (`no-store` unless a route sets Cache-Control)."""

    def __init__(self, app: ASGIApp, *, hsts: bool) -> None:
        self.app = app
        self.hsts = hsts

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        is_docs = str(scope.get("path", "")).startswith(_DOCS_PATHS)

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for k, v in _BASE_HEADERS.items():
                    headers.setdefault(k, v)
                if not is_docs:  # Swagger UI needs scripts; docs are disabled in prod anyway
                    headers.setdefault("content-security-policy", _API_CSP)
                headers.setdefault("cache-control", "no-store")
                if self.hsts:
                    headers.setdefault("strict-transport-security", _HSTS)
            await send(message)

        await self.app(scope, receive, send_wrapper)


class BodySizeLimitMiddleware:
    """Reject bodies over `max_bytes` with 413.

    With Content-Length the check is up front (h11 enforces the declared length). Without it
    (chunked), the body is buffered in memory up to the limit and replayed; exceptions raised
    mid-read would be turned into 400 by FastAPI's body parser, so this never raises downstream.
    """

    def __init__(
        self,
        app: ASGIApp,
        *,
        max_bytes: int,
        path_limits: Mapping[str, int] | None = None,
        pattern_limits: Sequence[tuple[re.Pattern[str], int]] | None = None,
    ) -> None:
        self.app = app
        self.max_bytes = max_bytes
        self.path_limits = dict(path_limits or {})
        self.pattern_limits = list(pattern_limits or ())

    def _limit_for(self, scope: Scope) -> int:
        path = str(scope.get("path", ""))
        if path in self.path_limits:
            return self.path_limits[path]
        for pattern, limit in self.pattern_limits:
            if pattern.match(path):
                return limit
        return self.max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        limit = self._limit_for(scope)
        declared = dict(scope["headers"]).get(b"content-length")
        if declared is not None:
            try:
                too_big = int(declared) > limit
            except ValueError:
                too_big = True
            if too_big:
                await self._reject(scope, receive, send)
                return
            await self.app(scope, receive, send)
            return

        chunks: list[bytes] = []
        seen = 0
        while True:
            message = await receive()
            if message["type"] != "http.request":  # disconnect: nothing to answer
                return
            body: bytes = message.get("body", b"")
            seen += len(body)
            if seen > limit:
                await self._reject(scope, receive, send)
                return
            chunks.append(body)
            if not message.get("more_body", False):
                break

        replayed = False

        async def replay() -> Message:
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": b"".join(chunks), "more_body": False}
            return await receive()

        await self.app(scope, replay, send)

    @staticmethod
    async def _reject(scope: Scope, receive: Receive, send: Send) -> None:
        rid = scope.get("state", {}).get("request_id")
        response = problem_response(413, "payload_too_large", request_id=rid)
        await response(scope, receive, send)


_VAULT_ITEM_PATH_RE: Final = re.compile(r"^/api/v1/cases/[0-9a-fA-F\-]+/items$")
_SHARE_ITEM_PATH_RE: Final = re.compile(r"^/api/v1/share/[0-9a-fA-F\-]+/items/[0-9a-fA-F\-]+$")


def install_security(app: FastAPI, settings: Settings) -> None:
    """Add the edge middlewares. Starlette runs the last-added one outermost, so the order below
    is innermost first; requests flow ProxyHeaders -> RequestId -> SecurityHeaders -> CORS ->
    ErrorBoundary -> BodySizeLimit -> app."""
    app.add_middleware(
        BodySizeLimitMiddleware,
        max_bytes=settings.max_body_bytes,
        path_limits={
            "/api/v1/detect/screenshot": settings.ocr_max_bytes,
            "/api/v1/packs/render": settings.vault_item_max_bytes,
            "/api/v1/verification/id/submit": 2 * settings.verification_id_max_bytes + 65_536,
        },
        pattern_limits=[
            (_VAULT_ITEM_PATH_RE, settings.vault_item_max_bytes),
            (_SHARE_ITEM_PATH_RE, settings.vault_item_max_bytes),
        ],
    )
    app.add_middleware(ErrorBoundaryMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,  # cookie sessions (plan 000 decision 3)
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["content-type", "x-csrf-token", "idempotency-key", "x-request-id"],
        expose_headers=["x-request-id", "retry-after"],
        max_age=600,
    )
    app.add_middleware(SecurityHeadersMiddleware, hsts=settings.app_env == "prod")
    app.add_middleware(RequestIdMiddleware)
    # Only X-Forwarded-For from these proxies is trusted; client IP is then used only for the
    # rate-limit HMAC and is never stored or logged.
    app.add_middleware(ProxyHeadersMiddleware, trusted_hosts=settings.trusted_proxies)

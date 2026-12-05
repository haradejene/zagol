"""RFC 7807 problem+json errors with stable `code` strings. No stack traces or input echoes.

Clients localize by `code`; `title` is a short English label for developers.
"""

from __future__ import annotations

from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.logging import get_logger

PROBLEM_JSON = "application/problem+json"

_STATUS_CODES: dict[int, str] = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    406: "not_acceptable",
    409: "conflict",
    413: "payload_too_large",
    415: "unsupported_media_type",
    422: "validation_error",
    429: "rate_limited",
    500: "internal_error",
    503: "service_unavailable",
}

log = get_logger(__name__)


class ProblemError(Exception):
    """Raise anywhere to return a problem+json response. `detail` must never contain content."""

    def __init__(
        self,
        status: int,
        code: str,
        title: str | None = None,
        detail: str | None = None,
        headers: dict[str, str] | None = None,
        extra: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(code)
        self.status = status
        self.code = code
        self.title = title or HTTPStatus(status).phrase
        self.detail = detail
        self.headers = headers or {}
        self.extra = extra or {}


def problem_body(
    status: int,
    code: str,
    title: str | None = None,
    detail: str | None = None,
    request_id: str | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "type": f"urn:zagol:problem:{code}",
        "title": title or HTTPStatus(status).phrase,
        "status": status,
        "code": code,
    }
    if detail:
        body["detail"] = detail
    if request_id:
        body["request_id"] = request_id
    if extra:
        body.update(extra)
    return body


def problem_response(
    status: int,
    code: str,
    *,
    title: str | None = None,
    detail: str | None = None,
    request_id: str | None = None,
    headers: dict[str, str] | None = None,
    extra: dict[str, Any] | None = None,
) -> JSONResponse:
    return JSONResponse(
        problem_body(status, code, title, detail, request_id, extra),
        status_code=status,
        media_type=PROBLEM_JSON,
        headers=headers,
    )


def _rid(request: Request) -> str | None:
    rid: str | None = getattr(request.state, "request_id", None)
    return rid


async def _problem_handler(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, ProblemError):  # registered for ProblemError only
        raise exc
    return problem_response(
        exc.status,
        exc.code,
        title=exc.title,
        detail=exc.detail,
        request_id=_rid(request),
        headers=exc.headers,
        extra=exc.extra,
    )


async def _http_handler(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, StarletteHTTPException):  # registered for StarletteHTTPException only
        raise exc
    code = _STATUS_CODES.get(exc.status_code, f"http_{exc.status_code}")
    # exc.detail from framework internals is generic; ours use ProblemError. Never echo it.
    return problem_response(
        exc.status_code, code, request_id=_rid(request), headers=dict(exc.headers or {})
    )


async def _validation_handler(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, RequestValidationError):  # registered for RequestValidationError only
        raise exc
    # Only location and error type: pydantic's `input`, `msg` and `ctx` can echo user content.
    errors = [
        {"loc": [str(p) for p in err.get("loc", ())], "type": str(err.get("type", "invalid"))}
        for err in exc.errors()
    ]
    return problem_response(
        422, "validation_error", request_id=_rid(request), extra={"errors": errors}
    )


def install_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(ProblemError, _problem_handler)
    app.add_exception_handler(StarletteHTTPException, _http_handler)
    app.add_exception_handler(RequestValidationError, _validation_handler)


class ErrorBoundaryMiddleware:
    """Catch anything unhandled: log the exception type only, answer 500 problem+json.

    Runs inside the request-id middleware and stops the exception from reaching uvicorn, which
    would print a full traceback (tracebacks can include content).
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = False

        async def send_wrapper(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        except Exception as exc:
            log.error("unhandled_exception", exc_type=type(exc).__name__)
            if started:
                return
            rid = scope.get("state", {}).get("request_id")
            response = problem_response(500, "internal_error", request_id=rid)
            await response(scope, receive, send)

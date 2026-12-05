"""Liveness (`/healthz`) and readiness (`/readyz`) endpoints.

Readiness runs every dependency check concurrently with a per-check timeout. Responses carry only
check names and `ok`/`fail`: never error messages, hosts or connection strings.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Mapping
from typing import Annotated, Literal

import anyio
from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import BaseModel
from sqlalchemy import text

from app.core.logging import get_logger
from app.core.resources import Resources
from app.core.settings import Settings, get_settings

Check = Callable[[], Awaitable[None]]
CheckState = Literal["ok", "fail"]

router = APIRouter(tags=["health"])
log = get_logger(__name__)


class HealthOut(BaseModel):
    status: Literal["ok"]


class ReadyOut(BaseModel):
    status: Literal["ready", "not_ready"]
    checks: dict[str, CheckState]


def build_checks(resources: Resources) -> dict[str, Check]:
    """Dependency checks for the live resources: db, redis and storage."""

    async def db() -> None:
        async with resources.engine.connect() as conn:
            await conn.execute(text("SELECT 1"))

    async def redis() -> None:
        await resources.redis.ping()

    async def storage() -> None:
        await anyio.to_thread.run_sync(lambda: resources.s3.head_bucket(Bucket=resources.bucket))

    return {"db": db, "redis": redis, "storage": storage}


def get_checks(request: Request) -> Mapping[str, Check]:
    """FastAPI dependency returning the readiness checks (overridden in tests)."""
    checks: Mapping[str, Check] = request.app.state.readiness_checks
    return checks


def _failure_reason(exc: BaseException) -> dict[str, object]:
    """Error type and, for S3, the service error code and HTTP status. Never the message:
    messages can carry hosts, bucket URLs or credentials fragments."""
    reason: dict[str, object] = {"error_type": type(exc).__name__}
    response = getattr(exc, "response", None)  # botocore ClientError
    if isinstance(response, dict):
        error = response.get("Error") or {}
        meta = response.get("ResponseMetadata") or {}
        if isinstance(error, dict) and isinstance(error.get("Code"), str):
            reason["error_code"] = error["Code"][:64]
        if isinstance(meta, dict) and isinstance(meta.get("HTTPStatusCode"), int):
            reason["http_status"] = meta["HTTPStatusCode"]
    return reason


async def _run(name: str, check: Check, timeout_s: float) -> CheckState:
    try:
        await asyncio.wait_for(check(), timeout=timeout_s)
    except Exception as exc:  # any failure means not ready; details are not exposed to clients
        log.warning("readiness_check_failed", check=name, **_failure_reason(exc))
        return "fail"
    return "ok"


@router.get(
    "/healthz",
    response_model=HealthOut,
    summary="Liveness probe",
    description="Returns 200 while the process is up. Does not touch dependencies.",
)
async def healthz() -> HealthOut:
    return HealthOut(status="ok")


@router.get(
    "/readyz",
    response_model=ReadyOut,
    summary="Readiness probe",
    description=(
        "Checks the database, Redis and object storage. Returns 200 when all pass, otherwise 503 "
        "with the failing check names. No error details are returned."
    ),
    responses={503: {"model": ReadyOut, "description": "At least one dependency is unavailable"}},
)
async def readyz(
    response: Response,
    checks: Annotated[Mapping[str, Check], Depends(get_checks)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> ReadyOut:
    names = list(checks)
    results = await asyncio.gather(
        *(_run(n, checks[n], settings.readiness_timeout_s) for n in names)
    )
    states: dict[str, CheckState] = dict(zip(names, results, strict=True))
    ready = all(s == "ok" for s in states.values())
    if not ready:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return ReadyOut(status="ready" if ready else "not_ready", checks=states)

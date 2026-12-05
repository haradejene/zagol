"""Principals and access dependencies.

Levels: anonymous (Tier 0), user (Tier 1), verified (Tier 2), trusted contact of a user,
org advocate, org manager, super admin. Admin levels also need a fresh TOTP check on the session
(FR-AUTH-3). Org and contact memberships come from `app.state.role_resolver`; the tables arrive in
S12 (trusted contacts) and S13 (orgs), so the default resolver grants nothing.

FR-REG-4: safety features never need Tier 2. `TIER1_PREFIXES` lists their routes and a test fails
if any of them depends on `require_verified`.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Annotated, Any, Literal, Protocol

from fastapi import Depends, Request
from fastapi.routing import APIRoute
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import sessions
from app.auth.deps import DB, SettingsDep
from app.auth.tokens import csrf_token, safe_equal, secret_key_bytes
from app.core.errors import ProblemError
from app.core.time import utcnow

OrgRole = Literal["advocate", "manager"]
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
TIER1_PREFIXES = tuple(
    f"/api/v1/{p}"
    for p in ("detect", "cases", "items", "packs", "photo", "codered", "stalking", "assistant",
              "circle", "danger", "share", "content", "ingest", "telegram")
)  # fmt: skip


@dataclass(frozen=True, slots=True)
class Roles:
    org_roles: Mapping[uuid.UUID, OrgRole] = field(default_factory=dict)
    super_admin: bool = False
    trusted_for: frozenset[uuid.UUID] = frozenset()


class RoleResolver(Protocol):
    async def __call__(self, db: AsyncSession, user_id: uuid.UUID) -> Roles: ...


async def no_roles(db: AsyncSession, user_id: uuid.UUID) -> Roles:
    return Roles()


@dataclass(frozen=True, slots=True)
class Principal:
    user_id: uuid.UUID
    session_id: uuid.UUID
    tier: int
    language: str
    mfa_verified_at: datetime | None
    roles: Roles


def _unauthorized() -> ProblemError:
    return ProblemError(401, "unauthenticated", detail="Sign in to continue.")


async def optional_principal(request: Request, db: DB, settings: SettingsDep) -> Principal | None:
    """Anonymous allowed. With a session cookie, unsafe methods must pass the CSRF check."""
    access = request.cookies.get(sessions.ACCESS_COOKIE)
    if not access:
        return None
    key = secret_key_bytes(settings)
    found = await sessions.authenticate(db, access, key=key)
    if found is None:
        return None
    session, user = found
    if request.method not in SAFE_METHODS:
        sent = request.headers.get(sessions.CSRF_HEADER, "")
        cookie = request.cookies.get(sessions.CSRF_COOKIE, "")
        expected = csrf_token(key, session.id)
        if not (sent and safe_equal(sent, cookie) and safe_equal(sent, expected)):
            raise ProblemError(403, "csrf_failed", detail="Missing or invalid CSRF token.")
    if user.status != "active":
        raise ProblemError(403, "account_locked")
    resolver: RoleResolver = getattr(request.app.state, "role_resolver", no_roles)
    return Principal(
        user_id=user.id,
        session_id=session.id,
        tier=user.tier,
        language=user.language,
        mfa_verified_at=session.mfa_verified_at,
        roles=await resolver(db, user.id),
    )


MaybePrincipal = Annotated[Principal | None, Depends(optional_principal)]


async def require_user(principal: MaybePrincipal) -> Principal:
    """Tier 1+ (pseudonymous account). Enough for every safety feature (FR-REG-4)."""
    if principal is None or principal.tier < 1:
        raise _unauthorized()
    return principal


CurrentUser = Annotated[Principal, Depends(require_user)]


async def require_verified(principal: CurrentUser) -> Principal:
    """Tier 2. Only the community (M14) needs this."""
    if principal.tier < 2:
        raise ProblemError(403, "verification_required", extra={"required_tier": 2})
    return principal


def _require_mfa(principal: Principal, max_age_s: int) -> None:
    at = principal.mfa_verified_at
    if at is None or utcnow() - at > timedelta(seconds=max_age_s):
        raise ProblemError(403, "mfa_required", detail="Two-step verification is required.")


def org_scope(principal: Principal, org_id: uuid.UUID, *roles: OrgRole) -> OrgRole:
    """Service-level check: the principal holds one of `roles` in this org (default: any)."""
    role = principal.roles.org_roles.get(org_id)
    if role is None or (roles and role not in roles):
        raise ProblemError(403, "org_forbidden")
    return role


def require_org_role(*roles: OrgRole) -> Callable[..., Awaitable[Principal]]:
    """Route dependency: path parameter `org_id` must be one of the principal's orgs."""

    async def dependency(
        org_id: uuid.UUID, principal: CurrentUser, settings: SettingsDep
    ) -> Principal:
        org_scope(principal, org_id, *roles)
        _require_mfa(principal, settings.admin_mfa_max_age_s)
        return principal

    return dependency


async def require_super_admin(principal: CurrentUser, settings: SettingsDep) -> Principal:
    if not principal.roles.super_admin:
        raise ProblemError(403, "forbidden")
    _require_mfa(principal, settings.admin_mfa_max_age_s)
    return principal


async def require_verification_admin(principal: CurrentUser, settings: SettingsDep) -> Principal:
    """Admin reviewer for Tier 2 queue and account revocation: super admin or active org manager,
    with fresh TOTP MFA."""
    is_org_manager = "manager" in principal.roles.org_roles.values()
    if not (principal.roles.super_admin or is_org_manager):
        raise ProblemError(403, "forbidden")
    _require_mfa(principal, settings.admin_mfa_max_age_s)
    return principal


async def require_trusted_contact(user_id: uuid.UUID, principal: CurrentUser) -> Principal:
    """Route dependency: the caller is an accepted trusted contact of path parameter `user_id`."""
    if user_id not in principal.roles.trusted_for:
        raise ProblemError(403, "not_trusted_contact")
    return principal


def route_requires_verified(route: APIRoute) -> bool:
    """True if `require_verified` appears anywhere in the route's dependency tree."""
    stack: list[Any] = [route.dependant]
    while stack:
        dep = stack.pop()
        if dep.call is require_verified:
            return True
        stack.extend(dep.dependencies)
    return False

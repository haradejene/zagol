"""Super admin API (FR-PAY-4): organisations, subscriptions, admin MFA resets. No case access.

Super admins are listed in `super_admins` (granted with `python -m scripts.grant_superadmin`).
Every route needs a fresh TOTP check and writes an audit row.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Response

from app.advocate import orgs, subscriptions
from app.advocate.audit import audit
from app.advocate.schemas import (
    ActivateIn,
    ExtendIn,
    OrgCreateIn,
    OrgOut,
    OrgStatusIn,
    SubscriptionOut,
)
from app.advocate.subscriptions import subscription_out
from app.auth.deps import DB
from app.auth.rbac import Principal, require_super_admin
from app.core.errors import ProblemError
from app.db.models import Organization, Subscription

router = APIRouter(prefix="/superadmin", tags=["superadmin"])
SuperAdminDep = Annotated[Principal, Depends(require_super_admin)]


def _org_out(org: Organization, sub: Subscription | None) -> OrgOut:
    return OrgOut(
        id=org.id, name=org.name, status=org.status, created_at=org.created_at,
        subscription=subscription_out(org.id, sub) if sub else None,
    )  # fmt: skip


@router.get("/orgs", response_model=list[OrgOut], summary="All organisations and plans")
async def list_orgs(principal: SuperAdminDep, db: DB) -> list[OrgOut]:
    return [_org_out(o, s) for o, s in await orgs.list_orgs(db)]


@router.post("/orgs", response_model=OrgOut, status_code=201, summary="Create an organisation")
async def create_org(body: OrgCreateIn, principal: SuperAdminDep, db: DB) -> OrgOut:
    org, member = await orgs.create_org(db, name=body.name, manager_user_id=body.manager_user_id)
    await audit(
        db, actor_kind="superadmin", actor_id=principal.user_id, action="superadmin.org.created",
        org_id=org.id, target_kind="organization", target_id=org.id, member_id=str(member.id),
    )  # fmt: skip
    return _org_out(org, await subscriptions.get_subscription(db, org.id))


@router.patch("/orgs/{org_id}", response_model=OrgOut, summary="Activate or suspend an org")
async def set_org_status(
    org_id: uuid.UUID, body: OrgStatusIn, principal: SuperAdminDep, db: DB
) -> OrgOut:
    org = await orgs.set_org_status(db, org_id, body.status)
    await audit(
        db, actor_kind="superadmin", actor_id=principal.user_id, action="superadmin.org.status",
        org_id=org.id, target_kind="organization", target_id=org.id, status=body.status,
    )  # fmt: skip
    return _org_out(org, await subscriptions.get_subscription(db, org.id))


@router.post(
    "/orgs/{org_id}/subscription/activate",
    response_model=SubscriptionOut,
    summary="Activate a plan from now for N months",
)
async def activate(
    org_id: uuid.UUID, body: ActivateIn, principal: SuperAdminDep, db: DB
) -> SubscriptionOut:
    sub = await subscriptions.activate(db, org_id, plan=body.plan, months=body.months)
    await audit(
        db, actor_kind="superadmin", actor_id=principal.user_id,
        action="superadmin.subscription.activated", org_id=org_id, target_kind="subscription",
        target_id=sub.id, plan=body.plan, months=body.months,
    )  # fmt: skip
    return subscription_out(org_id, sub)


@router.post(
    "/orgs/{org_id}/subscription/suspend",
    response_model=SubscriptionOut,
    summary="Suspend (AI features stop; case handling continues)",
)
async def suspend(org_id: uuid.UUID, principal: SuperAdminDep, db: DB) -> SubscriptionOut:
    sub = await subscriptions.suspend(db, org_id)
    await audit(
        db, actor_kind="superadmin", actor_id=principal.user_id,
        action="superadmin.subscription.suspended", org_id=org_id, target_kind="subscription",
        target_id=sub.id,
    )  # fmt: skip
    return subscription_out(org_id, sub)


@router.post(
    "/orgs/{org_id}/subscription/extend",
    response_model=SubscriptionOut,
    summary="Extend a paid plan by N months (also lifts a suspension)",
)
async def extend(
    org_id: uuid.UUID, body: ExtendIn, principal: SuperAdminDep, db: DB
) -> SubscriptionOut:
    sub = await subscriptions.extend(db, org_id, months=body.months)
    await audit(
        db, actor_kind="superadmin", actor_id=principal.user_id,
        action="superadmin.subscription.extended", org_id=org_id, target_kind="subscription",
        target_id=sub.id, months=body.months,
    )  # fmt: skip
    return subscription_out(org_id, sub)


@router.delete(
    "/mfa/{user_id}", status_code=204, summary="Reset an admin's TOTP (they must enrol again)"
)
async def reset_mfa(user_id: uuid.UUID, principal: SuperAdminDep, db: DB) -> Response:
    if not await orgs.reset_mfa(db, user_id):
        raise ProblemError(404, "mfa_not_enrolled")
    await audit(
        db, actor_kind="superadmin", actor_id=principal.user_id, action="superadmin.mfa.reset",
        target_kind="user", target_id=user_id,
    )  # fmt: skip
    return Response(status_code=204)

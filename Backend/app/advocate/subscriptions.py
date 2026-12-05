"""Organisation subscriptions (SRS 4.16, FR-PAY-1..4; FR-AIA-6).

Women never pay (FR-PAY-1): plans apply to organisations only. Basic case handling (inbox, case
view, status, notes, thread, referrals) works on every plan; AI features need an active Pro or
Enterprise plan; Insights is for dashboards (S15). Payment collection (FR-PAY-3) is out of scope
here: a super admin activates, suspends or extends a subscription by hand (FR-PAY-4). Prices are
not set in code (TODO: commercial terms from the team).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.advocate.schemas import SubscriptionOut
from app.core.errors import ProblemError
from app.core.time import utcnow
from app.db.models import Organization, Subscription

Plan = Literal["free", "pro", "insights", "enterprise"]
Feature = Literal["case_handling", "ai", "insights"]
PLAN_FEATURES: Final[dict[Plan, frozenset[Feature]]] = {
    "free": frozenset({"case_handling"}),
    "pro": frozenset({"case_handling", "ai"}),
    "insights": frozenset({"case_handling", "insights"}),
    "enterprise": frozenset({"case_handling", "ai", "insights"}),
}
MONTH: Final = timedelta(days=30)


@dataclass(frozen=True, slots=True)
class SubscriptionState:
    plan: Plan
    status: str
    period_end: datetime | None
    active: bool
    features: frozenset[Feature]


def state_of(sub: Subscription | None, *, now: datetime | None = None) -> SubscriptionState:
    """Effective state. No row, suspended, or past `period_end` falls back to free features."""
    if sub is None:
        return SubscriptionState("free", "none", None, False, PLAN_FEATURES["free"])
    at = now or utcnow()
    plan: Plan = sub.plan  # type: ignore[assignment]
    live = sub.status == "active" and (sub.period_end is None or sub.period_end > at)
    paid = live and plan != "free"
    features = PLAN_FEATURES[plan] if live else PLAN_FEATURES["free"]
    return SubscriptionState(plan, sub.status, sub.period_end, paid, features)


async def get_subscription(db: AsyncSession, org_id: uuid.UUID) -> Subscription | None:
    return await db.scalar(select(Subscription).where(Subscription.org_id == org_id))


async def _org(db: AsyncSession, org_id: uuid.UUID) -> Organization:
    org = await db.get(Organization, org_id)
    if org is None:
        raise ProblemError(404, "org_not_found")
    return org


async def activate(db: AsyncSession, org_id: uuid.UUID, *, plan: Plan, months: int) -> Subscription:
    """Start (or restart) a plan now for `months` months. `free` has no end date."""
    await _org(db, org_id)
    now = utcnow()
    sub = await get_subscription(db, org_id)
    if sub is None:
        sub = Subscription(org_id=org_id, period_start=now)
        db.add(sub)
    sub.plan = plan
    sub.status = "active"
    sub.period_start = now
    sub.period_end = None if plan == "free" else now + MONTH * months
    await db.flush()
    return sub


async def suspend(db: AsyncSession, org_id: uuid.UUID) -> Subscription:
    sub = await get_subscription(db, org_id)
    if sub is None:
        raise ProblemError(404, "subscription_not_found")
    sub.status = "suspended"
    await db.flush()
    return sub


async def extend(db: AsyncSession, org_id: uuid.UUID, *, months: int) -> Subscription:
    """Add months from the later of now and the current end; also lifts a suspension."""
    sub = await get_subscription(db, org_id)
    if sub is None or sub.plan == "free":
        raise ProblemError(409, "nothing_to_extend", detail="Activate a paid plan first.")
    now = utcnow()
    base = max(now, sub.period_end) if sub.period_end else now
    sub.period_end = base + MONTH * months
    sub.status = "active"
    await db.flush()
    return sub


def subscription_out(org_id: uuid.UUID, sub: Subscription | None) -> SubscriptionOut:
    st = state_of(sub)
    return SubscriptionOut(
        org_id=org_id, plan=st.plan, status=st.status, period_end=st.period_end,
        active=st.active, features=sorted(st.features),
    )  # fmt: skip


def require_feature(state: SubscriptionState, feature: Feature) -> None:
    """402 when the org has no active paid plan; 403 when the plan lacks the feature."""
    if feature in state.features:
        return
    if not state.active:
        raise ProblemError(
            402,
            "subscription_required",
            detail="This feature needs an active organisation subscription.",
            extra={"feature": feature},
        )
    raise ProblemError(
        403,
        "plan_feature_unavailable",
        detail="Your organisation's plan does not include this feature.",
        extra={"feature": feature, "plan": state.plan},
    )

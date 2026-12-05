"""Opt-in case contribution and k-anonymous, organization-scoped analytics API."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.auth.deps import DB, SettingsDep
from app.auth.rbac import CurrentUser, Principal, require_org_role
from app.core.errors import ProblemError
from app.insights import service
from app.insights.schemas import (
    InsightContributionIn,
    InsightFunnelOut,
    InsightOptInOut,
    InsightOverviewOut,
    InsightTrendsOut,
)

router = APIRouter(tags=["insights"])
OrgMember = Annotated[Principal, Depends(require_org_role())]


async def get_analytics_db(request: Request) -> AsyncIterator[AsyncSession]:
    factory: async_sessionmaker[AsyncSession] | None = getattr(
        request.app.state, "analytics_sessionmaker", None
    )
    if factory is None:
        raise ProblemError(503, "analytics_unavailable")
    async with factory() as db:
        yield db


AnalyticsDB = Annotated[AsyncSession, Depends(get_analytics_db)]


def _reject_filters(request: Request) -> None:
    if request.query_params:
        raise ProblemError(
            422,
            "insight_filters_not_supported",
            detail="Insights use fixed releases; query filters are not supported.",
        )


@router.post(
    "/cases/{case_id}/insights",
    response_model=InsightOptInOut,
    status_code=201,
    summary="Opt a shared case into anonymous organization insights",
)
async def opt_in(
    case_id: uuid.UUID,
    body: InsightContributionIn,
    org_id: uuid.UUID,
    principal: CurrentUser,
    db: DB,
) -> InsightOptInOut:
    await service.opt_in_case(
        db,
        user_id=principal.user_id,
        case_id=case_id,
        org_id=org_id,
        values=body.model_dump(),
    )
    return InsightOptInOut()


@router.delete(
    "/cases/{case_id}/insights",
    status_code=204,
    summary="Stop future anonymous insight contributions for a case",
)
async def opt_out(case_id: uuid.UUID, principal: CurrentUser, db: DB) -> None:
    await service.opt_out_case(db, user_id=principal.user_id, case_id=case_id)


@router.get(
    "/insights/orgs/{org_id}/overview",
    response_model=InsightOverviewOut,
    summary="Organization insight overview (fixed, k-anonymous release)",
)
async def get_overview(
    org_id: uuid.UUID,
    request: Request,
    _member: OrgMember,
    analytics_db: AnalyticsDB,
    settings: SettingsDep,
) -> InsightOverviewOut:
    _reject_filters(request)
    cells = await service.overview(analytics_db, org_id=org_id, k=settings.k_anon_min)
    return InsightOverviewOut(
        dimensions=cells,
        data_source=service.data_source(cells),
        synthetic_data_included=any(cell.synthetic for cell in cells),
        k_anon_min=settings.k_anon_min,
    )


@router.get(
    "/insights/orgs/{org_id}/trends",
    response_model=InsightTrendsOut,
    summary="Organization weekly insight trends (fixed, k-anonymous release)",
)
async def get_trends(
    org_id: uuid.UUID,
    request: Request,
    _member: OrgMember,
    analytics_db: AnalyticsDB,
    settings: SettingsDep,
) -> InsightTrendsOut:
    _reject_filters(request)
    cells = await service.trends(analytics_db, org_id=org_id, k=settings.k_anon_min)
    return InsightTrendsOut(
        dimensions=cells,
        data_source=service.data_source(cells),
        synthetic_data_included=any(cell.synthetic for cell in cells),
        k_anon_min=settings.k_anon_min,
    )


@router.get(
    "/insights/orgs/{org_id}/funnel",
    response_model=InsightFunnelOut,
    summary="Organization reported → referred → resolved funnel",
)
async def get_funnel(
    org_id: uuid.UUID,
    request: Request,
    _member: OrgMember,
    db: DB,
    settings: SettingsDep,
) -> InsightFunnelOut:
    _reject_filters(request)
    values = await service.funnel(db, org_id=org_id, k=settings.k_anon_min)
    if values is None:
        return InsightFunnelOut(
            reported=None,
            referred=None,
            resolved=None,
            suppressed=True,
            k_anon_min=settings.k_anon_min,
        )
    reported, referred, resolved = values
    return InsightFunnelOut(
        reported=reported,
        referred=referred,
        resolved=resolved,
        suppressed=False,
        k_anon_min=settings.k_anon_min,
    )

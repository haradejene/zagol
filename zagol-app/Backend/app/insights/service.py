"""Anonymous event writes and disclosure-controlled organization aggregates."""

from __future__ import annotations

import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal

from sqlalchemy import Select, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ProblemError
from app.db.models import Case, InsightEvent, SharedCase
from app.insights.schemas import InsightCell

DIMENSIONS = ("abuse_type", "severity", "platform", "region_coarse", "language")
VISIBLE_CASE_STATUSES = ("received", "in_progress", "referred", "resolved")


@dataclass(frozen=True, slots=True)
class AggregateRow:
    dimension: str
    value: str
    count: int
    synthetic: bool
    observed: bool
    week: date | None = None


def current_week(now: datetime | None = None) -> date:
    today = (now or datetime.now(UTC)).date()
    return today - timedelta(days=today.weekday())


async def opt_in_case(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    case_id: uuid.UUID,
    org_id: uuid.UUID,
    values: dict[str, str],
) -> None:
    """Atomically opt in an owned, org-shared case and write its content-free event."""
    case = await db.scalar(
        select(Case).where(Case.id == case_id, Case.user_id == user_id).with_for_update()
    )
    if case is None:
        raise ProblemError(404, "case_not_found")
    if case.insight_contributed:
        raise ProblemError(409, "insights_already_opted_in")

    shared = await db.scalar(
        select(SharedCase.id).where(
            SharedCase.case_id == case_id,
            SharedCase.org_id == org_id,
            SharedCase.status.in_(VISIBLE_CASE_STATUSES),
        )
    )
    if shared is None:
        raise ProblemError(404, "shared_case_not_found")

    case.insight_opt_in = True
    case.insight_contributed = True
    db.add(InsightEvent(org_id=org_id, week=current_week(), **values))
    await db.flush()


async def opt_out_case(db: AsyncSession, *, user_id: uuid.UUID, case_id: uuid.UUID) -> None:
    """Stop future contributions. Past anonymous events cannot be linked back to a case."""
    case = await db.scalar(
        select(Case).where(Case.id == case_id, Case.user_id == user_id).with_for_update()
    )
    if case is None:
        raise ProblemError(404, "case_not_found")
    case.insight_opt_in = False
    await db.flush()


async def _set_org_rls(db: AsyncSession, org_id: uuid.UUID) -> None:
    await db.execute(
        text("SELECT set_config('app.insights_org_id', :org_id, true)"),
        {"org_id": str(org_id)},
    )


async def _event_rows(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    dimension: str,
    with_week: bool,
) -> list[AggregateRow]:
    if dimension not in DIMENSIONS:
        raise ValueError("unknown insight dimension")
    await _set_org_rls(db, org_id)
    column = getattr(InsightEvent, dimension)
    fields: list[Any] = [column.label("value"), func.count().label("count")]
    group_by: list[Any] = [column]
    if with_week:
        fields.append(InsightEvent.week)
        group_by.append(InsightEvent.week)
    fields.extend(
        (
            func.bool_or(InsightEvent.synthetic).label("synthetic"),
            func.bool_or(~InsightEvent.synthetic).label("observed"),
        )
    )
    stmt: Select[Any] = (
        select(*fields).where(InsightEvent.org_id == org_id).group_by(*group_by).order_by(column)
    )
    if with_week:
        stmt = stmt.order_by(InsightEvent.week, column)
    rows = (await db.execute(stmt)).all()
    return [
        AggregateRow(
            dimension=dimension,
            value=str(row.value),
            count=int(row.count),
            synthetic=bool(row.synthetic),
            observed=bool(row.observed),
            week=row.week if with_week else None,
        )
        for row in rows
    ]


def release_cells(rows: list[AggregateRow], k: int) -> list[InsightCell]:
    """Merge small categories and round all released counts down to k-sized buckets.

    All routes use these fixed, unfiltered releases. No exact count below k or re-filtering
    interface is exposed; bucketed counts also keep differences between releases in k units.
    """
    grouped: dict[tuple[str, date | None], list[AggregateRow]] = defaultdict(list)
    for row in rows:
        grouped[(row.dimension, row.week)].append(row)

    output: list[InsightCell] = []
    for (dimension, week), cells in grouped.items():
        other: list[AggregateRow] = []
        for cell in cells:
            if cell.value == "other" or cell.count < k:
                other.append(cell)
            else:
                output.append(_released_cell(cell, value=cell.value, k=k))
        if other:
            total = sum(cell.count for cell in other)
            if total >= k:
                merged = AggregateRow(
                    dimension=dimension,
                    value="other",
                    count=total,
                    synthetic=any(cell.synthetic for cell in other),
                    observed=any(cell.observed for cell in other),
                    week=week,
                )
                output.append(_released_cell(merged, value="other", k=k))

    return sorted(
        output,
        key=lambda c: (c.dimension, c.week or date.min, c.value),
    )


def _released_cell(row: AggregateRow, *, value: str, k: int) -> InsightCell:
    count = (row.count // k) * k
    source: Literal["synthetic", "observed", "mixed"]
    if row.synthetic and row.observed:
        source = "mixed"
    elif row.synthetic:
        source = "synthetic"
    else:
        source = "observed"
    return InsightCell(
        dimension=row.dimension,
        value=value,
        week=row.week,
        count=count,
        source=source,
        synthetic=row.synthetic,
    )


def data_source(cells: list[InsightCell]) -> Literal["synthetic", "observed", "mixed", "none"]:
    sources = {cell.source for cell in cells}
    if not sources:
        return "none"
    if sources == {"synthetic"}:
        return "synthetic"
    if sources == {"observed"}:
        return "observed"
    return "mixed"


async def overview(db: AsyncSession, *, org_id: uuid.UUID, k: int) -> list[InsightCell]:
    rows: list[AggregateRow] = []
    for dimension in DIMENSIONS:
        rows.extend(await _event_rows(db, org_id=org_id, dimension=dimension, with_week=False))
    return release_cells(rows, k)


async def trends(db: AsyncSession, *, org_id: uuid.UUID, k: int) -> list[InsightCell]:
    rows: list[AggregateRow] = []
    for dimension in DIMENSIONS:
        rows.extend(await _event_rows(db, org_id=org_id, dimension=dimension, with_week=True))
    return release_cells(rows, k)


async def funnel(db: AsyncSession, *, org_id: uuid.UUID, k: int) -> tuple[int, int, int] | None:
    """Compute cumulative reported → referred → resolved counts from shared-case status."""
    reported = int(
        await db.scalar(
            select(func.count(SharedCase.id)).where(
                SharedCase.org_id == org_id,
                SharedCase.status.in_(VISIBLE_CASE_STATUSES),
            )
        )
        or 0
    )
    referred = int(
        await db.scalar(
            select(func.count(SharedCase.id)).where(
                SharedCase.org_id == org_id,
                SharedCase.status.in_(("referred", "resolved")),
            )
        )
        or 0
    )
    resolved = int(
        await db.scalar(
            select(func.count(SharedCase.id)).where(
                SharedCase.org_id == org_id,
                SharedCase.status == "resolved",
            )
        )
        or 0
    )
    return release_funnel(reported, referred, resolved, k)


def release_funnel(
    reported: int, referred: int, resolved: int, k: int
) -> tuple[int, int, int] | None:
    if min(reported, referred, resolved) < k:
        return None
    return (
        (reported // k) * k,
        (referred // k) * k,
        (resolved // k) * k,
    )

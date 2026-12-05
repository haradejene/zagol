from __future__ import annotations

import uuid

import pytest
from starlette.requests import Request

from app.core.errors import ProblemError
from app.db.models.insights import InsightEvent
from app.insights.router import _reject_filters
from app.insights.schemas import InsightContributionIn, InsightOverviewOut
from app.insights.service import AggregateRow, data_source, release_cells, release_funnel
from scripts.seed_insights import seed

K = 10


def test_small_cells_merge_or_are_suppressed_and_counts_are_bucketed() -> None:
    rows = [
        AggregateRow("abuse_type", "threat", 9, False, True),
        AggregateRow("abuse_type", "harassment", 8, True, False),
        AggregateRow("abuse_type", "sextortion", 19, False, True),
        AggregateRow("platform", "telegram", 4, False, True),
    ]

    cells = release_cells(rows, K)

    assert {(cell.dimension, cell.value) for cell in cells} == {
        ("abuse_type", "other"),
        ("abuse_type", "sextortion"),
    }
    assert all(cell.count >= K and cell.count % K == 0 for cell in cells)
    merged = next(cell for cell in cells if cell.value == "other")
    assert merged.count == K
    assert merged.source == "mixed"
    assert merged.synthetic


def test_filtering_is_rejected_to_prevent_adaptive_differencing() -> None:
    for query in (b"week=2026-12-01", b"platform=telegram", b"week=2026-12-01&language=am"):
        request = Request(
            {
                "type": "http",
                "method": "GET",
                "path": "/api/v1/insights/orgs/test/overview",
                "query_string": query,
                "headers": [],
            }
        )
        with pytest.raises(ProblemError, match="insight_filters_not_supported"):
            _reject_filters(request)


def test_all_released_count_differences_remain_in_k_sized_buckets() -> None:
    left = release_cells([AggregateRow("platform", "telegram", 37, False, True)], K)[0]
    right = release_cells([AggregateRow("platform", "telegram", 24, False, True)], K)[0]

    assert left.count == 30
    assert right.count == 20
    assert (left.count - right.count) >= K
    assert (left.count - right.count) % K == 0


def test_funnel_is_suppressed_as_a_whole_when_any_stage_is_small() -> None:
    assert release_funnel(100, 25, 9, K) is None
    assert release_funnel(39, 29, 19, K) == (30, 20, 10)


def test_synthetic_label_survives_into_overview_response() -> None:
    cells = release_cells(
        [AggregateRow("platform", "telegram", 19, True, False)],
        K,
    )
    response = InsightOverviewOut(
        dimensions=cells,
        data_source=data_source(cells),
        synthetic_data_included=any(cell.synthetic for cell in cells),
        k_anon_min=K,
    )

    assert response.synthetic_data_included
    assert response.data_source == "synthetic"
    assert response.dimensions[0].synthetic


def test_event_has_no_person_or_case_identifiers_or_text_columns() -> None:
    columns = set(InsightEvent.__table__.columns.keys())

    assert columns == {
        "id",
        "org_id",
        "abuse_type",
        "severity",
        "platform",
        "region_coarse",
        "week",
        "language",
        "synthetic",
        "created_at",
    }
    assert not columns.intersection({"case_id", "user_id", "text", "body", "message"})


def test_contribution_schema_rejects_identifiers_and_free_text() -> None:
    values = {
        "abuse_type": "threat",
        "severity": "high",
        "platform": "telegram",
        "region_coarse": "addis_ababa",
        "language": "am",
    }
    assert InsightContributionIn.model_validate(values)

    for forbidden in ({"case_id": str(uuid.uuid4())}, {"text": "synthetic free text"}):
        with pytest.raises(ValueError, match="validation error"):
            InsightContributionIn.model_validate({**values, **forbidden})


@pytest.mark.asyncio
async def test_seeded_events_are_marked_synthetic() -> None:
    class CaptureSession:
        def __init__(self) -> None:
            self.rows: list[InsightEvent] = []

        def add_all(self, rows: list[InsightEvent]) -> None:
            self.rows = rows

        async def flush(self) -> None:
            return None

    session = CaptureSession()
    inserted = await seed(session, org_id=uuid.uuid4(), count=12)  # type: ignore[arg-type]

    assert inserted == 12
    assert len(session.rows) == 12
    assert all(row.synthetic for row in session.rows)

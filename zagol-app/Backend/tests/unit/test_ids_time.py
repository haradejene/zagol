"""S2: UUIDv7 ids and UTC helpers."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta, timezone

import pytest
from freezegun import freeze_time

from app.core.ids import new_id, parse_id, uuid7
from app.core.time import ensure_utc, isoformat_z, utc_today, utcnow


def test_uuid7_version_variant_and_order() -> None:
    ids = [uuid7() for _ in range(5000)]
    assert all(u.version == 7 and u.variant == uuid.RFC_4122 for u in ids)
    assert ids == sorted(ids)
    assert len(set(ids)) == len(ids)


def test_uuid7_embeds_time() -> None:
    before = int(datetime.now(UTC).timestamp() * 1000)
    ms = new_id().int >> 80
    assert abs(ms - before) < 5000


def test_parse_id_strict() -> None:
    u = new_id()
    assert parse_id(str(u)) == u
    for bad in ("not-a-uuid", "{" + str(u) + "}", str(u).replace("-", "")):
        with pytest.raises(ValueError, match=r"uuid|hexadecimal"):
            parse_id(bad)


def test_utc_helpers() -> None:
    assert utcnow().tzinfo is UTC
    eat = timezone(timedelta(hours=3))
    assert ensure_utc(datetime(2026, 9, 11, 3, 0, tzinfo=eat)) == datetime(2026, 9, 11, tzinfo=UTC)
    with pytest.raises(ValueError, match="naive"):
        ensure_utc(datetime(2026, 1, 1))
    assert isoformat_z(datetime(2026, 12, 4, 9, 30, tzinfo=UTC)) == "2026-12-04T09:30:00Z"


@freeze_time("2026-09-10 23:30:00+00:00")
def test_utc_today_is_utc_not_local() -> None:
    assert str(utc_today()) == "2026-09-10"

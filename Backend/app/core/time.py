"""UTC helpers. Store UTC everywhere; naive datetimes are rejected, never guessed."""

from __future__ import annotations

from datetime import UTC, date, datetime


def utcnow() -> datetime:
    """Timezone-aware current time in UTC."""
    return datetime.now(UTC)


def utc_today() -> date:
    return utcnow().date()


def ensure_utc(dt: datetime) -> datetime:
    """Convert an aware datetime to UTC. Naive datetimes raise ValueError."""
    if dt.tzinfo is None or dt.tzinfo.utcoffset(dt) is None:
        raise ValueError("naive datetime")
    return dt.astimezone(UTC)


def isoformat_z(dt: datetime) -> str:
    """ISO 8601 in UTC with a `Z` suffix, e.g. 2026-12-04T09:30:00Z."""
    return ensure_utc(dt).isoformat().replace("+00:00", "Z")

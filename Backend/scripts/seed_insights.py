"""Generate synthetic-only InsightEvent rows for an existing organization."""

from __future__ import annotations

import argparse
import asyncio
import sys
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import get_settings
from app.db.models.insights import (
    ABUSE_TYPES,
    LANGUAGES,
    PLATFORMS,
    REGIONS,
    SEVERITIES,
    InsightEvent,
)
from app.db.session import create_engine, make_sessionmaker
from app.insights.service import current_week


async def seed(session: AsyncSession, *, org_id: uuid.UUID, count: int) -> int:
    session.add_all(
        [
            InsightEvent(
                org_id=org_id,
                abuse_type=ABUSE_TYPES[index % len(ABUSE_TYPES)],
                severity=SEVERITIES[index % len(SEVERITIES)],
                platform=PLATFORMS[index % len(PLATFORMS)],
                region_coarse=REGIONS[index % len(REGIONS)],
                week=current_week(),
                language=LANGUAGES[index % len(LANGUAGES)],
                synthetic=True,
            )
            for index in range(count)
        ]
    )
    await session.flush()
    return count


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--org-id", required=True, type=uuid.UUID)
    parser.add_argument("--count", type=int, default=100)
    args = parser.parse_args()
    if not 1 <= args.count <= 100_000:
        parser.error("--count must be between 1 and 100000")

    settings = get_settings()
    if settings.app_env == "prod":
        print("seed_insights: refusing to run in prod", file=sys.stderr)
        return 1
    engine = create_engine(settings.database_url, role=settings.db_role or None)
    try:
        async with make_sessionmaker(engine)() as session:
            count = await seed(session, org_id=args.org_id, count=args.count)
            await session.commit()
    finally:
        await engine.dispose()
    print(f"seed_insights: inserted {count} records labelled synthetic")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))

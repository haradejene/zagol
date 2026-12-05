from __future__ import annotations

import pytest
from pydantic import SecretStr
from sqlalchemy import func, select

from app.db.models import InsightEvent
from app.db.session import create_engine, make_sessionmaker
from scripts.demo_e2e import WEBHOOK_SECRET, run_demo
from scripts.seed import DEMO_ORG_ID, prepare_assets, seed
from tests.helpers.telegram_bot import FakeTelegramSession, fake_bot

pytestmark = pytest.mark.integration


async def test_srs_demo_runs_against_synthetic_seed(api) -> None:
    settings = api.settings
    settings.telegram_webhook_secret = SecretStr(WEBHOOK_SECRET)
    settings.telegram_bot_username = "zagol_synthetic_bot"

    engine = create_engine(settings.database_url, role=None)
    try:
        async with make_sessionmaker(engine)() as session:
            first = await seed(session, settings)
            await session.commit()
        async with make_sessionmaker(engine)() as session:
            second = await seed(session, settings)
            await session.commit()
            synthetic_events = await session.scalar(
                select(func.count())
                .select_from(InsightEvent)
                .where(
                    InsightEvent.org_id == DEMO_ORG_ID,
                    InsightEvent.synthetic.is_(True),
                )
            )
        assert first["synthetic_insight_events_added"] == 120
        assert second["synthetic_insight_events_added"] == 0
        assert synthetic_events == 120

        assets = await prepare_assets(settings, embedder_name="hashing")
        assert assets["synthetic_benchmark_rows"] > 0
        assert assets["kb_documents"] > 0

        old_bot = api.app.state.telegram_bot
        if old_bot is not None:
            await old_bot.session.close()
        telegram = FakeTelegramSession()
        api.app.state.telegram_bot = fake_bot(telegram)
        output_lines: list[str] = []
        await run_demo(api.app, settings, engine, telegram, emit=output_lines.append)

        checkpoints = [line for line in output_lines if "[synthetic]" in line]
        assert len(checkpoints) == 13
        assert all("[synthetic]" in checkpoint for checkpoint in checkpoints)
        assert [checkpoint.split()[2] for checkpoint in checkpoints] == [
            f"{number:02d}/13" for number in range(1, 14)
        ]
        assert any("synthetic benchmark:" in line for line in output_lines)
    finally:
        await engine.dispose()

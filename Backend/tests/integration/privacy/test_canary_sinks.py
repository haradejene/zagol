"""Integration canary: scan durable infrastructure and queue payloads after all registered flows."""

from __future__ import annotations

import pytest

from app.db.session import create_engine
from tests.integration.auth.conftest import Api
from tests.privacy.canary import Canaries, scan
from tests.privacy.erasure import dump_db_text, dump_job_payloads, dump_object_storage, dump_redis
from tests.privacy.test_canary import _install_canary_routes, _run

pytestmark = [pytest.mark.integration, pytest.mark.privacy]


async def test_registered_flows_leave_no_canary_in_durable_sinks(api: Api) -> None:
    canaries = Canaries()
    _install_canary_routes(api.app, leaky=False)
    responses = await _run(api.app, canaries)

    owner_engine = create_engine(api.settings.database_url, role=None)
    try:
        db_dump = await dump_db_text(owner_engine)
    finally:
        await owner_engine.dispose()

    sinks = {
        **responses,
        "database": db_dump,
        "redis": await dump_redis(api.resources.redis),
        "object_storage": await dump_object_storage(
            api.resources.s3,
            [api.settings.s3_bucket, api.settings.s3_id_bucket],
        ),
        "job_payloads": await dump_job_payloads(api.resources.redis),
    }
    assert set(sinks) >= {
        "logs",
        "http",
        "database",
        "redis",
        "object_storage",
        "job_payloads",
    }
    hits = scan(sinks, canaries)
    assert hits == [], hits

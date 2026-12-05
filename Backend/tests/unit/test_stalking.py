"""S11: Stateless Stalking Check-up tests (questions <= 12, table-driven evaluator, templates)."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from app.core.settings import Settings
from app.main import create_app
from app.stalking.questions import QUESTIONS


def _app(tmp_path: Any) -> FastAPI:
    return create_app(Settings(app_env="test", stage1_model_dir=str(tmp_path / "no_s1")))


async def _client(app: FastAPI) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


async def test_stalking_questions_at_most_12_and_localized(tmp_path: Any) -> None:
    app = _app(tmp_path)
    assert len(QUESTIONS) <= 12
    async with await _client(app) as c:
        r_en = await c.get("/api/v1/stalking/questions?lang=en")
        r_am = await c.get("/api/v1/stalking/questions?lang=am")
    assert r_en.status_code == 200
    assert r_am.status_code == 200
    assert len(r_en.json()["questions"]) == len(QUESTIONS)
    assert r_en.json()["fallback"] is False
    assert r_am.json()["fallback"] is True


STALKING_CASES: list[tuple[str, dict[str, bool], str, list[str]]] = [
    ("none", {}, "low", []),
    ("doxxing-only", {"public_doxxing": True}, "low", ["act_doxxing_cleanup"]),
    (
        "medium-sessions",
        {"unknown_logins": True, "two_factor_missing": True},
        "medium",
        ["act_revoke_sessions", "act_enable_2fa"],
    ),
    (
        "high-spyware-and-location",
        {"spyware_signs": True, "location_sharing": True},
        "high",
        ["act_safe_device_first", "act_stop_location", "act_device_reset_advice"],
    ),
    (
        "critical-physical-safety",
        {"safety_threat": True, "shared_passwords": True},
        "critical",
        ["act_immediate_safety", "act_change_passwords", "act_enable_2fa"],
    ),
]


@pytest.mark.parametrize(
    ("answers", "expected_level", "expected_actions"),
    [row[1:] for row in STALKING_CASES],
    ids=[row[0] for row in STALKING_CASES],
)
async def test_stalking_evaluator_table(
    tmp_path: Any,
    answers: dict[str, bool],
    expected_level: str,
    expected_actions: list[str],
) -> None:
    app = _app(tmp_path)
    async with await _client(app) as c:
        r = await c.post("/api/v1/stalking/evaluate", json={"answers": answers})
    assert r.status_code == 200
    body = r.json()
    assert body["risk_level"] == expected_level
    assert "SAFE ORDER WARNING" in body["safe_order_warning"]
    got_ids = [a["action_id"] for a in body["actions"]]
    assert got_ids == expected_actions
    priorities = [a["priority"] for a in body["actions"]]
    assert priorities == sorted(priorities)

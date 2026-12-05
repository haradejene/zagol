"""BP 9: case risk score (table-driven factors and bands) and danger assessment (pure logic)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.ai.danger import assess_danger
from app.ai.fusion import DangerFlags
from app.ai.reasons import Severity
from app.ai.risk import ItemMeta, score_case

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
S = Severity


def item(
    hours_ago: float, sev: Severity, *codes: str, channel: str | None = "telegram"
) -> ItemMeta:
    return ItemMeta(NOW - timedelta(hours=hours_ago), sev, frozenset(codes), channel)


RISK_TABLE: list[tuple[str, list[ItemMeta], bool, int, str, set[str], str]] = [
    # (id, items, contact_after_block, score, band, factor codes, trend)
    ("empty", [], False, 0, "low", set(), "stable"),
    ("one-low", [item(1, S.LOW)], False, 5, "low", {"max_severity"}, "stable"),
    ("one-high", [item(1, S.HIGH)], False, 30, "elevated", {"max_severity"}, "stable"),
    ("critical-floor", [item(1, S.CRITICAL)], False, 45, "high",
     {"max_severity", "critical_floor"}, "stable"),
    ("freq-24h-3", [item(h, S.LOW) for h in (1, 2, 3)], False, 10, "low",
     {"max_severity", "frequency_24h"}, "rising"),
    ("freq-24h-10-and-7d", [item(h, S.LOW) for h in range(10)], False, 19, "low",
     {"max_severity", "frequency_24h", "frequency_7d"}, "rising"),
    ("freq-7d-20", [item(h * 7, S.LOW) for h in range(20)], False, 18, "low",
     {"max_severity", "frequency_24h", "frequency_7d"}, "rising"),
    ("channels-2", [item(1, S.LOW), item(2, S.LOW, channel="sms")], False, 9, "low",
     {"max_severity", "channels"}, "stable"),
    ("channels-3", [item(1, S.LOW), item(2, S.LOW, channel="sms"),
                    item(3, S.LOW, channel="facebook")], False, 18, "low",
     {"max_severity", "channels", "frequency_24h"}, "rising"),
    ("location", [item(1, S.HIGH, "KNOWS_LOCATION")], False, 42, "elevated",
     {"max_severity", "knows_location"}, "stable"),
    ("routine", [item(1, S.HIGH, "KNOWS_ROUTINE")], False, 40, "elevated",
     {"max_severity", "knows_routine"}, "stable"),
    ("weapon", [item(1, S.MEDIUM, "WEAPON_MENTION")], False, 27, "elevated",
     {"max_severity", "weapon_mention"}, "stable"),
    ("payment+deadline", [item(1, S.CRITICAL, "PAYMENT_DEMAND", "TIME_PRESSURE")], False, 55,
     "high", {"max_severity", "payment_with_deadline"}, "stable"),
    ("payment-and-deadline-in-different-items",
     [item(1, S.MEDIUM, "PAYMENT_DEMAND"), item(2, S.LOW, "TIME_PRESSURE")], False, 15, "low",
     {"max_severity"}, "stable"),
    ("after-block", [item(1, S.LOW)], True, 15, "low", {"max_severity", "contact_after_block"},
     "stable"),
    ("block-flag-only", [], True, 10, "low", {"contact_after_block"}, "stable"),
    ("persistence", [item(1, S.LOW), item(24 * 20, S.LOW)], False, 11, "low",
     {"max_severity", "persistence"}, "stable"),
    ("escalation", [item(24 * 10, S.LOW), item(1, S.HIGH)], False, 40, "elevated",
     {"max_severity", "escalation"}, "rising"),
    ("falling", [item(24 * 8 + h, S.MEDIUM) for h in range(4)], False, 15, "low",
     {"max_severity"}, "falling"),
    ("critical-band",
     [item(1, S.CRITICAL, "VIOLENCE_THREAT", "KNOWS_LOCATION", "WEAPON_MENTION",
           "PAYMENT_DEMAND", "TIME_PRESSURE"), item(2, S.HIGH, channel="sms")], False, 83,
     "critical", {"max_severity", "knows_location", "weapon_mention", "payment_with_deadline",
                  "channels"}, "stable"),
    ("capped-at-100",
     [item(h, S.CRITICAL, "KNOWS_LOCATION", "KNOWS_ROUTINE", "WEAPON_MENTION",
           "PAYMENT_DEMAND", "TIME_PRESSURE", channel=f"c{h % 3}") for h in range(12)]
     + [item(24 * 30, S.LOW)], True, 100, "critical",
     {"max_severity", "escalation", "frequency_24h", "frequency_7d", "channels",
      "knows_location", "knows_routine", "weapon_mention", "payment_with_deadline",
      "contact_after_block", "persistence"}, "rising"),
]  # fmt: skip


@pytest.mark.parametrize(
    ("items", "blocked", "score", "band", "factors", "trend"),
    [row[1:] for row in RISK_TABLE],
    ids=[row[0] for row in RISK_TABLE],
)
def test_risk_table(
    items: list[ItemMeta], blocked: bool, score: int, band: str, factors: set[str], trend: str
) -> None:
    r = score_case(items, now=NOW, contact_after_block=blocked)
    assert r.score == score
    assert r.band == band
    assert {f.code for f in r.factors} == factors
    assert r.trend == trend
    assert r.suggest_circle_alert == (band in ("high", "critical"))
    assert all(f.note_key == f"factor.{f.code}" for f in r.factors)
    assert sum(f.weight for f in r.factors) >= r.score  # capped, never inflated


@pytest.mark.parametrize(
    ("score", "band"), [(0, "low"), (24, "low"), (25, "elevated"), (49, "elevated"),
                        (50, "high"), (74, "high"), (75, "critical"), (100, "critical")],
)  # fmt: skip
def test_band_edges(score: int, band: str) -> None:
    from app.ai.risk import _band

    assert _band(score) == band


def test_every_factor_has_an_english_note() -> None:
    from app.core.i18n import TemplateCatalog

    catalog = TemplateCatalog()
    rows = [r for row in RISK_TABLE for r in score_case(row[1], now=NOW,
            contact_after_block=row[2]).factors]  # fmt: skip
    for f in rows:
        assert catalog.get("risk", f.note_key, "en").text
    for band in ("low", "elevated", "high", "critical"):
        assert catalog.get("risk", f"band.{band}", "en").text


DANGER_TABLE: list[tuple[str, set[str], DangerFlags | None, str, tuple[str, ...]]] = [
    ("nothing", set(), None, "none", ()),
    ("insult", {"INSULT_GENDERED"}, None, "none", ()),
    ("self-harm-rule", {"SELF_HARM_SIGNAL"}, None, "urgent", ("self_harm_cue",)),
    ("violence-alone", {"VIOLENCE_THREAT"}, None, "concern", ("violence_threat",)),
    ("violence+location", {"VIOLENCE_THREAT", "KNOWS_LOCATION"}, None, "urgent",
     ("violence_with_specifics",)),
    ("violence+weapon", {"VIOLENCE_THREAT", "WEAPON_MENTION"}, None, "urgent",
     ("violence_with_specifics",)),
    ("violence+deadline", {"VIOLENCE_THREAT", "TIME_PRESSURE"}, None, "urgent",
     ("violence_with_deadline",)),
    ("location-alone", {"KNOWS_LOCATION"}, None, "concern", ("knows_location_or_routine",)),
    ("weapon-alone", {"WEAPON_MENTION"}, None, "concern", ("weapon_mention",)),
    ("stage2-self-harm", set(), DangerFlags(self_harm=True), "urgent", ("stage2_self_harm",)),
    ("stage2-violence", {"INSULT_GENDERED"}, DangerFlags(imminent_violence=True), "urgent",
     ("stage2_imminent_violence",)),
    ("quoted-threat-not-downgraded", {"VIOLENCE_THREAT", "KNOWS_ROUTINE", "BENIGN_QUOTE"}, None,
     "urgent", ("violence_with_specifics",)),
]  # fmt: skip


@pytest.mark.parametrize(
    ("codes", "flags", "level", "reasons"),
    [row[1:] for row in DANGER_TABLE],
    ids=[row[0] for row in DANGER_TABLE],
)
def test_danger_table(
    codes: set[str], flags: DangerFlags | None, level: str, reasons: tuple[str, ...]
) -> None:
    a = assess_danger(codes, flags)
    assert a.level == level
    assert a.reasons == reasons
    assert a.suggest_circle_alert == (level == "urgent")

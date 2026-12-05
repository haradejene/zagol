"""Case risk score (AI_SPEC section 10): deterministic, explainable, table-tested.

Input: per-item metadata only (severity, reason codes, time, channel, hashed sender); never text.
Output: score 0-100, band, factors (each with a template `note_key`), trend.

Points (sum, capped at 100):
| factor                 | rule                                                    | points |
|------------------------|---------------------------------------------------------|--------|
| max_severity           | highest item severity: low 5, medium 15, high 30, crit 45 | 5-45 |
| escalation             | max severity in last 7 days > max before (earlier items) | 10    |
| frequency_24h          | items in last 24 h: >= 3 -> 5, >= 10 -> 10              | 5/10   |
| frequency_7d           | items in last 7 d: >= 7 -> 4, >= 20 -> 8                | 4/8    |
| channels               | distinct channels: 2 -> 4, >= 3 -> 8                    | 4/8    |
| knows_location         | any KNOWS_LOCATION                                      | 12     |
| knows_routine          | any KNOWS_ROUTINE                                       | 10     |
| weapon_mention         | any WEAPON_MENTION                                      | 12     |
| payment_with_deadline  | one item with PAYMENT_DEMAND and TIME_PRESSURE           | 10     |
| contact_after_block    | flag supplied by her                                    | 10     |
| persistence            | first to last item spans more than 14 days               | 6      |

Bands: < 25 low, < 50 elevated, < 75 high, else critical. A critical item lifts the band to at
least `high` (factor `critical_floor`, 0 points). Bands drive UI copy and the Trusted Circle
suggestion (`high`/`critical`). The score stays in her/advocate context and never judges anyone.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final, Literal

from app.ai.reasons import ReasonCode, Severity

Band = Literal["low", "elevated", "high", "critical"]
Trend = Literal["stable", "rising", "falling"]
R = ReasonCode

SEVERITY_POINTS: Final[dict[Severity, int]] = {
    Severity.NONE: 0, Severity.LOW: 5, Severity.MEDIUM: 15, Severity.HIGH: 30,
    Severity.CRITICAL: 45,
}  # fmt: skip
BAND_EDGES: Final[tuple[tuple[int, Band], ...]] = ((25, "low"), (50, "elevated"), (75, "high"))
BAND_ORDER: Final[tuple[Band, ...]] = ("low", "elevated", "high", "critical")
CODE_FACTORS: Final[tuple[tuple[ReasonCode, str, int], ...]] = (
    (R.KNOWS_LOCATION, "knows_location", 12),
    (R.KNOWS_ROUTINE, "knows_routine", 10),
    (R.WEAPON_MENTION, "weapon_mention", 12),
)


@dataclass(frozen=True, slots=True)
class ItemMeta:
    at: datetime
    severity: Severity
    reason_codes: frozenset[str] = frozenset()
    channel: str | None = None
    sender: str | None = None  # hashed sender tag; unused by the score, kept for later factors


@dataclass(frozen=True, slots=True)
class Factor:
    code: str
    weight: int
    note_key: str


@dataclass(frozen=True, slots=True)
class RiskScore:
    score: int
    band: Band
    factors: tuple[Factor, ...]
    trend: Trend
    suggest_circle_alert: bool


def _band(score: int) -> Band:
    for edge, band in BAND_EDGES:
        if score < edge:
            return band
    return "critical"


def score_case(
    items: Sequence[ItemMeta], *, now: datetime, contact_after_block: bool = False
) -> RiskScore:
    factors: list[Factor] = []

    def add(code: str, weight: int) -> None:
        factors.append(Factor(code, weight, f"factor.{code}"))

    if not items and not contact_after_block:
        return RiskScore(0, "low", (), "stable", False)

    week, day = now - timedelta(days=7), now - timedelta(hours=24)
    max_sev = max((i.severity for i in items), default=Severity.NONE)
    if max_sev > Severity.NONE:
        add("max_severity", SEVERITY_POINTS[max_sev])

    recent = [i for i in items if i.at >= week]
    earlier = [i for i in items if i.at < week]
    recent_max = max((i.severity for i in recent), default=Severity.NONE)
    earlier_max = max((i.severity for i in earlier), default=Severity.NONE)
    escalating = bool(earlier) and recent_max > earlier_max
    if escalating:
        add("escalation", 10)

    n24 = sum(1 for i in items if i.at >= day)
    if n24 >= 10:
        add("frequency_24h", 10)
    elif n24 >= 3:
        add("frequency_24h", 5)
    n7 = len(recent)
    if n7 >= 20:
        add("frequency_7d", 8)
    elif n7 >= 7:
        add("frequency_7d", 4)

    channels = {i.channel for i in items if i.channel}
    if len(channels) >= 3:
        add("channels", 8)
    elif len(channels) == 2:
        add("channels", 4)

    all_codes = set().union(*(i.reason_codes for i in items)) if items else set()
    for code, name, pts in CODE_FACTORS:
        if code in all_codes:
            add(name, pts)
    if any({R.PAYMENT_DEMAND, R.TIME_PRESSURE} <= i.reason_codes for i in items):
        add("payment_with_deadline", 10)
    if contact_after_block:
        add("contact_after_block", 10)
    if items and max(i.at for i in items) - min(i.at for i in items) > timedelta(days=14):
        add("persistence", 6)

    score = min(100, sum(f.weight for f in factors))
    band = _band(score)
    if max_sev == Severity.CRITICAL and BAND_ORDER.index(band) < BAND_ORDER.index("high"):
        band = "high"
        add("critical_floor", 0)

    prev = [i for i in earlier if i.at >= week - timedelta(days=7)]
    if escalating or (n7 >= 3 and n7 > 1.5 * len(prev)):
        trend: Trend = "rising"
    elif len(prev) >= 2 and n7 < len(prev) / 2:
        trend = "falling"
    else:
        trend = "stable"
    return RiskScore(score, band, tuple(factors), trend, band in ("high", "critical"))

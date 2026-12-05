"""Danger protocol detection (AI_SPEC section 14). Pure and deterministic.

Two signals: rule cues (self-harm; imminent violence = a violence threat plus specifics or a
deadline) and Stage-2 `danger` flags. Levels: none | concern | urgent.

- `urgent` forces the Danger Protocol screen (emergency contacts, a trusted person, a Trusted Circle
  alert *suggestion*). Rules are checked first: an urgent rule hit never waits for an LLM.
- Nothing here contacts anyone (FR-CIR-5, CLAUDE rule 4). Quoted/forwarded messages are not
  downgraded: a threat she forwards is still a threat to her.
- Prefer false alarms (CLAUDE rule 7): any self-harm cue is urgent.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from typing import Final, Literal

from app.ai.fusion import DangerFlags
from app.ai.reasons import ReasonCode

DangerLevel = Literal["none", "concern", "urgent"]
R = ReasonCode
SPECIFICS: Final = frozenset({R.KNOWS_LOCATION, R.KNOWS_ROUTINE, R.WEAPON_MENTION})


@dataclass(frozen=True, slots=True)
class DangerAssessment:
    level: DangerLevel
    reasons: tuple[str, ...]  # stable codes, never content
    suggest_circle_alert: bool
    used_llm: bool = False


def assess_danger(
    reason_codes: Collection[str], flags: DangerFlags | None = None, *, used_llm: bool = False
) -> DangerAssessment:
    codes = {str(c) for c in reason_codes}
    urgent: list[str] = []
    concern: list[str] = []
    if R.SELF_HARM_SIGNAL in codes:
        urgent.append("self_harm_cue")
    if R.VIOLENCE_THREAT in codes:
        if codes & SPECIFICS:
            urgent.append("violence_with_specifics")
        elif R.TIME_PRESSURE in codes:
            urgent.append("violence_with_deadline")
        else:
            concern.append("violence_threat")
    if flags is not None:
        if flags.self_harm:
            urgent.append("stage2_self_harm")
        if flags.imminent_violence:
            urgent.append("stage2_imminent_violence")
    if codes & {R.KNOWS_LOCATION, R.KNOWS_ROUTINE} and not urgent:
        concern.append("knows_location_or_routine")
    if R.WEAPON_MENTION in codes and not urgent:
        concern.append("weapon_mention")
    if urgent:
        return DangerAssessment("urgent", tuple(dict.fromkeys(urgent)), True, used_llm)
    if concern:
        return DangerAssessment("concern", tuple(dict.fromkeys(concern)), False, used_llm)
    return DangerAssessment("none", (), False, used_llm)

"""Deterministic, stateless Stalking Check-up evaluator (SRS FR-STK-2..5)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from app.core.i18n import Lang, TemplateCatalog
from app.stalking.questions import QUESTIONS

ACTION_ORDER: Final[dict[str, int]] = {
    "act_immediate_safety": 1,
    "act_safe_device_first": 2,
    "act_stop_location": 3,
    "act_revoke_sessions": 4,
    "act_change_passwords": 5,
    "act_enable_2fa": 6,
    "act_check_cloud_sync": 7,
    "act_doxxing_cleanup": 8,
    "act_device_reset_advice": 9,
}


@dataclass(frozen=True, slots=True)
class RankedAction:
    action_id: str
    priority: int
    text: str
    safe_device_required: bool


@dataclass(frozen=True, slots=True)
class StalkingEvaluation:
    risk_score: int
    risk_level: str  # low | medium | high | critical
    safe_order_warning: str
    actions: tuple[RankedAction, ...]
    fallback: bool


def evaluate_stalking(
    answers: dict[str, bool], catalog: TemplateCatalog, lang: Lang
) -> StalkingEvaluation:
    score = 0
    action_priority: dict[str, int] = {}
    action_safe_dev: dict[str, bool] = {}

    for q in QUESTIONS:
        if answers.get(q.id, False):
            score += q.weight
            for act in q.action_keys:
                prio = ACTION_ORDER.get(act, 99)
                if act not in action_priority or prio < action_priority[act]:
                    action_priority[act] = prio
                action_safe_dev[act] = action_safe_dev.get(act, False) or q.safe_device_required

    score = min(score, 100)
    if answers.get("safety_threat", False) or score >= 70:
        level = "critical"
    elif score >= 40:
        level = "high"
    elif score >= 15:
        level = "medium"
    else:
        level = "low"

    warning_r = catalog.get("stalking", "safe_order_warning", lang)
    fallback = warning_r.fallback

    ranked: list[RankedAction] = []
    for act_id, prio in sorted(action_priority.items(), key=lambda kv: kv[1]):
        r = catalog.get("stalking", act_id, lang)
        fallback |= r.fallback
        ranked.append(
            RankedAction(
                action_id=act_id,
                priority=prio,
                text=r.text,
                safe_device_required=action_safe_dev[act_id],
            )
        )

    return StalkingEvaluation(
        risk_score=score,
        risk_level=level,
        safe_order_warning=warning_r.text,
        actions=tuple(ranked),
        fallback=fallback,
    )

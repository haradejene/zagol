"""Stalking Check-up questions (<= 12, SRS FR-STK-1). Stateless, no device scanning."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from app.core.i18n import Lang, TemplateCatalog


@dataclass(frozen=True, slots=True)
class QuestionSpec:
    id: str
    template_key: str
    weight: int
    action_keys: tuple[str, ...]
    safe_device_required: bool = False


QUESTIONS: Final[tuple[QuestionSpec, ...]] = (
    QuestionSpec("safety_threat", "q_safety_threat", 40, ("act_immediate_safety",), True),
    QuestionSpec(
        "device_access",
        "q_device_access",
        25,
        ("act_safe_device_first", "act_device_reset_advice"),
        True,
    ),
    QuestionSpec(
        "spyware_signs",
        "q_spyware_signs",
        25,
        ("act_safe_device_first", "act_device_reset_advice"),
        True,
    ),
    QuestionSpec(
        "unknown_logins", "q_unknown_logins", 20, ("act_revoke_sessions", "act_enable_2fa"), False
    ),
    QuestionSpec(
        "shared_passwords",
        "q_shared_passwords",
        20,
        ("act_change_passwords", "act_enable_2fa"),
        True,
    ),
    QuestionSpec("location_sharing", "q_location_sharing", 20, ("act_stop_location",), False),
    QuestionSpec(
        "knows_private_info",
        "q_knows_private_info",
        15,
        ("act_safe_device_first", "act_stop_location"),
        True,
    ),
    QuestionSpec("cloud_sync", "q_cloud_sync", 15, ("act_check_cloud_sync",), False),
    QuestionSpec("public_doxxing", "q_public_doxxing", 10, ("act_doxxing_cleanup",), False),
    QuestionSpec("two_factor_missing", "q_two_factor_missing", 10, ("act_enable_2fa",), False),
)


@dataclass(frozen=True, slots=True)
class LocalizedQuestion:
    id: str
    text: str
    fallback: bool


def load_questions(catalog: TemplateCatalog, lang: Lang) -> list[LocalizedQuestion]:
    out: list[LocalizedQuestion] = []
    for q in QUESTIONS:
        r = catalog.get("stalking", q.template_key, lang)
        out.append(LocalizedQuestion(id=q.id, text=r.text, fallback=r.fallback))
    return out

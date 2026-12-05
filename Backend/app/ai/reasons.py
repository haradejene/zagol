"""Stable enums used across the AI layer (AI_SPEC sections 4 and 7). Never rename a value."""

from __future__ import annotations

from enum import IntEnum, StrEnum
from typing import Final, Literal, get_args


class ReasonCode(StrEnum):
    PAYMENT_DEMAND = "PAYMENT_DEMAND"
    PHOTO_EXPOSURE_THREAT = "PHOTO_EXPOSURE_THREAT"
    TIME_PRESSURE = "TIME_PRESSURE"
    VIOLENCE_THREAT = "VIOLENCE_THREAT"
    WEAPON_MENTION = "WEAPON_MENTION"
    SEXUAL_COERCION = "SEXUAL_COERCION"
    KNOWS_LOCATION = "KNOWS_LOCATION"
    KNOWS_ROUTINE = "KNOWS_ROUTINE"
    DOXXING_REVEAL = "DOXXING_REVEAL"
    STALKING_SIGNAL = "STALKING_SIGNAL"
    REPEATED_CONTACT = "REPEATED_CONTACT"
    INSULT_GENDERED = "INSULT_GENDERED"
    SEXUAL_HARASSMENT = "SEXUAL_HARASSMENT"
    IMPERSONATION_CLAIM = "IMPERSONATION_CLAIM"
    SELF_HARM_SIGNAL = "SELF_HARM_SIGNAL"
    BENIGN_QUOTE = "BENIGN_QUOTE"
    BENIGN_BANTER = "BENIGN_BANTER"


Category = Literal[
    "sextortion", "threat", "harassment", "doxxing_threat", "stalking", "impersonation"
]
CATEGORIES: Final[tuple[str, ...]] = get_args(Category)

Lang = Literal["am", "am-Latn", "om", "ti", "en", "unknown"]
Script = Literal["ethiopic", "latin", "mixed", "none"]


class Severity(IntEnum):
    """Ordered so max() and comparisons work. Serialize with `.name.lower()`."""

    NONE = 0
    LOW = 1
    MEDIUM = 2
    HIGH = 3
    CRITICAL = 4

    @property
    def label(self) -> str:
        return self.name.lower()


# Severity a single strong hit implies on its own (AI_SPEC section 7 definitions).
REASON_SEVERITY: Final[dict[ReasonCode, Severity]] = {
    ReasonCode.PAYMENT_DEMAND: Severity.MEDIUM,  # alone it is ambiguous; combos escalate
    ReasonCode.PHOTO_EXPOSURE_THREAT: Severity.HIGH,  # sextortion without a deadline
    ReasonCode.TIME_PRESSURE: Severity.LOW,
    ReasonCode.VIOLENCE_THREAT: Severity.HIGH,  # explicit threat without specifics
    ReasonCode.WEAPON_MENTION: Severity.MEDIUM,
    ReasonCode.SEXUAL_COERCION: Severity.HIGH,
    ReasonCode.KNOWS_LOCATION: Severity.HIGH,  # stalking: knows where she is
    ReasonCode.KNOWS_ROUTINE: Severity.HIGH,
    ReasonCode.DOXXING_REVEAL: Severity.HIGH,
    ReasonCode.STALKING_SIGNAL: Severity.MEDIUM,
    ReasonCode.REPEATED_CONTACT: Severity.LOW,
    ReasonCode.INSULT_GENDERED: Severity.LOW,
    ReasonCode.SEXUAL_HARASSMENT: Severity.MEDIUM,
    ReasonCode.IMPERSONATION_CLAIM: Severity.MEDIUM,
    ReasonCode.SELF_HARM_SIGNAL: Severity.CRITICAL,  # any self-harm signal is critical
    ReasonCode.BENIGN_QUOTE: Severity.NONE,
    ReasonCode.BENIGN_BANTER: Severity.NONE,
}

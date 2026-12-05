"""Evidence extractor (AI_SPEC section 11, plan 000 C6). Suggestions only; she edits everything.

Facts are found deterministically on the ORIGINAL text, in memory, during one consented request
(handles and links come from the redaction map, amounts and deadlines from rule spans). No LLM sees
original text: the optional Stage-2 call inside `Detector.detect_deep` gets redacted text only, and
only feeds the `threat_summary_key` enum. Nothing is stored or logged.
"""

from __future__ import annotations

import re
from collections.abc import Collection
from dataclasses import dataclass
from typing import Final

from app.ai.redaction import RedactionResult

THREAT_SUMMARY_KEYS: Final = (
    "self_harm_risk",
    "sextortion_payment_deadline",
    "sextortion_payment",
    "image_exposure_threat",
    "violence_with_specifics",
    "violence_threat",
    "doxxing",
    "stalking",
    "sexual_coercion",
    "impersonation",
    "sexual_harassment",
    "gendered_insult",
    "repeated_contact",
    "none",
)

PLATFORMS: Final[tuple[tuple[str, re.Pattern[str]], ...]] = tuple(
    (name, re.compile(pat, re.IGNORECASE))
    for name, pat in (
        ("telegram", r"\btelegram\b|\bt\.me/|\btg://"),
        ("facebook", r"\bfacebook\b|\bfb\.com\b|\bmessenger\b|\bfacebook\.com/"),
        ("instagram", r"\binstagram\b|\binsta\b|\binstagram\.com/"),
        ("tiktok", r"\btiktok\b|\btiktok\.com/"),
        ("whatsapp", r"\bwhatsapp\b|\bwa\.me/"),
        ("x", r"\btwitter\b|\bx\.com/"),
        ("youtube", r"\byoutube\b|\byoutu\.be/"),
        ("sms", r"\bsms\b|\btext message\b"),
    )
)
_TIMESTAMP_RE: Final = re.compile(
    r"\b(?:\d{4}-\d{2}-\d{2}(?:[ T]\d{1,2}:\d{2})?|\d{1,2}[/.]\d{1,2}[/.]\d{2,4}|"
    r"\d{1,2}:\d{2}\s?(?:am|pm)?)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class Extraction:
    platform_guess: str | None
    sender_handle: str | None
    amounts: tuple[str, ...]
    deadlines: tuple[str, ...]
    threat_summary_key: str
    timestamps_found: tuple[str, ...]
    suggestion: bool = True  # always: she reviews and edits every field


def threat_summary_key(reason_codes: Collection[str]) -> str:
    c = {str(x) for x in reason_codes}
    pay, exp, dl = "PAYMENT_DEMAND" in c, "PHOTO_EXPOSURE_THREAT" in c, "TIME_PRESSURE" in c
    specifics = c & {"KNOWS_LOCATION", "KNOWS_ROUTINE", "WEAPON_MENTION"}
    checks = (
        ("self_harm_risk", "SELF_HARM_SIGNAL" in c),
        ("sextortion_payment_deadline", pay and exp and dl),
        ("sextortion_payment", pay and exp),
        ("image_exposure_threat", exp),
        ("violence_with_specifics", "VIOLENCE_THREAT" in c and bool(specifics)),
        ("violence_threat", "VIOLENCE_THREAT" in c),
        ("doxxing", "DOXXING_REVEAL" in c),
        ("stalking", bool(c & {"KNOWS_LOCATION", "KNOWS_ROUTINE", "STALKING_SIGNAL"})),
        ("sexual_coercion", "SEXUAL_COERCION" in c),
        ("impersonation", "IMPERSONATION_CLAIM" in c),
        ("sexual_harassment", "SEXUAL_HARASSMENT" in c),
        ("gendered_insult", "INSULT_GENDERED" in c),
        ("repeated_contact", "REPEATED_CONTACT" in c),
    )
    return next((key for key, hit in checks if hit), "none")


def _uniq(values: list[str], limit: int = 10) -> tuple[str, ...]:
    """Distinct values, dropping any contained in a longer one ("24 hours" in "in 24 hours")."""
    vals = list(dict.fromkeys(v.strip() for v in values if v.strip()))
    keep = [v for v in vals if not any(v != o and v.lower() in o.lower() for o in vals)]
    return tuple(keep)[:limit]


def extract_facts(
    text: str,
    red: RedactionResult,
    spans: Collection[tuple[int, int, str | None, str | None]],
    reason_codes: Collection[str],
) -> Extraction:
    """`spans` are (start, end, reason_code, signal) in original coordinates (DetectResult)."""
    platform = next((name for name, pat in PLATFORMS if pat.search(text)), None)
    handles = [v for k, v in red.mapping.items() if k.startswith("[HANDLE_")]
    links = [v for k, v in red.mapping.items() if k.startswith("[URL_") and "t.me/" in v.lower()]
    sender = handles[0] if handles else (links[0] if links else None)
    amounts = [text[s:e] for s, e, code, sig in spans if sig == "amount" and code is None]
    paid = [text[s:e] for s, e, code, sig in spans if sig == "amount" and code is not None]
    deadlines = [text[s:e] for s, e, code, _ in spans if code == "TIME_PRESSURE"]
    return Extraction(
        platform_guess=platform,
        sender_handle=sender,
        amounts=_uniq(paid or amounts),
        deadlines=_uniq(deadlines),
        threat_summary_key=threat_summary_key(reason_codes),
        timestamps_found=_uniq(_TIMESTAMP_RE.findall(text)),
    )

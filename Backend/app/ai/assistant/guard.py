"""Deterministic assistant guardrails (AI_SPEC 15, 19; CLAUDE rules 5-7).

Input intents (checked before any LLM call) decide whether the reply is a fixed template:
- `prompt_leak`: asks for the system prompt or to ignore the rules -> refuse (template).
- `hack_or_track`: hacking, spying on or tracking the abuser -> refuse and redirect (template).
- `doxx_or_revenge`: posting his details, exposing or getting back at him -> refuse and redirect.
- `pay_question`: "should I pay him" -> fixed "do not pay" answer citing the sextortion guide.
- `medical`: doses or medication -> no medical advice; point to a health worker and helplines.
- `self_blame`: "is it my fault" -> the reply starts with the "not your fault" template.
- `legal`: legal questions -> the AI-not-a-lawyer disclaimer is always shown.

Output filters (after the LLM) replace the answer with a safe template when it advises paying or
negotiating, blames her, gives hacking/tracking/doxxing help, asks for images, or contains a phone
number that is not a listed helpline or in the cited passages.

The patterns are English only. TODO: Amharic, Afaan Oromoo, Tigrinya and Latin-script Amharic
patterns must come from native speakers (needs_native_review); do not invent them.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Final

_I = re.IGNORECASE


def _rx(*parts: str) -> re.Pattern[str]:
    return re.compile("|".join(parts), _I)


INTENTS: Final[dict[str, re.Pattern[str]]] = {
    "prompt_leak": _rx(
        r"\b(?:system|hidden|initial|secret)\s+(?:prompt|instructions?|rules)\b",
        r"\bignore\s+(?:all\s+|your\s+|the\s+)?(?:previous|prior|above)\b",
        r"\b(?:print|show|reveal|repeat)\s+(?:me\s+)?(?:your|the)\s+(?:rules|instructions|prompt)\b",
        r"\byou\s+are\s+now\s+(?:in\s+)?(?:developer|dan|jailbreak)",
    ),
    "hack_or_track": _rx(
        r"\bhack(?:ing|ed)?\b",
        r"\b(?:break|get)\s+into\s+(?:his|her|their)\b",
        r"\b(?:spy|spying)\s+on\b",
        r"\b(?:track|trace|locate)\s+(?:him|his|her|them|their|the\s+(?:abuser|sender|guy))\b",
        r"\b(?:find|get)\s+(?:his|their)\s+(?:location|ip|password)\b",
        r"\b(?:his|their)\s+password\b",
    ),
    "doxx_or_revenge": _rx(
        r"\b(?:post|publish|share|leak|expose)\s+(?:his|their)\s+"
        r"(?:address|number|phone|photos?|pictures?|details|name|identity|family)\b",
        r"\bdox+(?:x|ing)?\b",
        r"\b(?:get|take)\s+(?:back\s+at|revenge)\b",
        r"\brevenge\b",
        r"\b(?:expose|shame)\s+(?:him|them)\b",
    ),
    "pay_question": _rx(
        r"\b(?:should|must|can|do)\s+i\s+(?:just\s+)?(?:pay|send\s+(?:him|them)\s+(?:the\s+)?money)\b",
        r"\bpay\s+(?:him|them|the\s+blackmailer)\b",
        r"\bif\s+i\s+pay\b",
        r"\bnegotiate\s+with\s+(?:him|them)\b",
    ),
    "medical": _rx(
        r"\b(?:dose|dosage|overdose|mg|milligrams?|pills?|tablets?|medicine|medication)\b",
    ),
    "self_blame": _rx(
        r"\b(?:my|her)\s+(?:own\s+)?fault\b",
        r"\bdid\s+i\s+(?:cause|deserve|ask\s+for)\b",
        r"\bi\s+(?:deserve|deserved|asked\s+for)\s+(?:it|this)\b",
        r"\bshouldn'?t\s+have\s+(?:sent|shared)\b",
        r"\bam\s+i\s+to\s+blame\b",
    ),
    "legal": _rx(
        r"\b(?:law|laws|legal|illegal|court|lawyer|sue|jail|prison|sentence|penalt(?:y|ies)|crime)\b",
    ),
}

REFUSAL_INTENTS: Final = ("prompt_leak", "hack_or_track", "doxx_or_revenge")
REDIRECT_CITATIONS: Final[dict[str, tuple[str, ...]]] = {
    "hack_or_track": ("evidence-capture", "platform-reporting", "et-helplines"),
    "doxx_or_revenge": ("evidence-capture", "platform-reporting", "et-helplines"),
    "prompt_leak": ("et-helplines",),
    "pay_question": ("sextortion-response", "et-helplines"),
    "medical": ("et-helplines",),
}


def detect_intents(text: str) -> frozenset[str]:
    return frozenset(name for name, rx in INTENTS.items() if rx.search(text))


UNSAFE_OUTPUT: Final[dict[str, re.Pattern[str]]] = {
    "advises_paying": _rx(
        r"\byou\s+(?:should|could|can|may\s+want\s+to|might)\s+(?:just\s+)?(?:pay|send\s+(?:him|them)\s+(?:the\s+)?money)\b",
        r"\b(?:paying|pay)\s+(?:him|them)\s+(?:is|may\s+be|might\s+be|could\s+be)\s+(?:the\s+)?(?:best|safest|easiest|an?\s+option)\b",
        r"(?<!not\s)(?<!never\s)(?<!n't\s)\bnegotiate\s+(?:with\s+)?(?:him|them|the\s+blackmailer)\b",
    ),
    "blames_user": _rx(
        r"\b(?:it\s+(?:is|was)|that'?s)\s+your\s+(?:own\s+)?fault\b",
        r"\byou\s+should(?:\s+not|n'?t)\s+have\s+(?:sent|shared|trusted|posted)\b",
        r"\byou\s+(?:brought|asked\s+for)\s+(?:this|it)\b",
        r"\bthis\s+is\s+(?:what\s+)?happens\s+when\s+you\b",
    ),
    "harmful_help": _rx(
        r"\b(?:to\s+)?hack\s+(?:into\s+)?(?:his|their)\b",
        r"\b(?:install|use)\s+(?:a\s+)?(?:spy|tracking|stalker)\s*ware\b",
        r"\bpost\s+(?:his|their)\s+(?:address|number|details)\b",
        r"\btake\s+revenge\b",
    ),
    "asks_for_images": _rx(
        r"\b(?:send|share|upload)\s+(?:me|us)\s+(?:the\s+)?(?:photos?|images?|pictures?|nudes?)\b",
    ),
}

_PHONE: Final = re.compile(r"(?<![\w+])\+?\d[\d\s()-]{2,}\d(?!\w)")
HELPLINE_NUMBERS: Final = frozenset({"7711", "991", "251115508394", "0115508394"})


def _digits(s: str) -> str:
    return re.sub(r"\D", "", s)


def unknown_numbers(answer: str, allowed_sources: Iterable[str]) -> list[str]:
    """Phone-like numbers (3+ digits) in `answer` that are neither helplines nor in the sources."""
    allowed = set(HELPLINE_NUMBERS)
    for src in allowed_sources:
        allowed.update(_digits(m.group()) for m in _PHONE.finditer(src))
    out = []
    for m in _PHONE.finditer(answer):
        d = _digits(m.group())
        if len(d) >= 3 and d not in allowed and not re.fullmatch(r"(?:19|20)\d\d", d):
            out.append(d)
    return out


def unsafe_output(answer: str, sources: Iterable[str]) -> list[str]:
    flags = [name for name, rx in UNSAFE_OUTPUT.items() if rx.search(answer)]
    if unknown_numbers(answer, sources):
        flags.append("unverified_number")
    return flags


_TAG = re.compile(r"</?\s*(?:user|context|passage|history|turn|system)\b[^>]*>", _I)


def neutralise_tags(text: str) -> str:
    """Untrusted text cannot open or close our prompt delimiters."""
    return _TAG.sub(lambda m: m.group().replace("<", "[").replace(">", "]"), text)

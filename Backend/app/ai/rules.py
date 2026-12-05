"""Rule engine (AI_SPEC section 4): lexicon hits -> RuleResult, with deterministic combinations.

Matching runs on `NormalizedText.norm` (regex) or its tokens/phonetic keys (phrase, token); every
span is mapped back to the original text. Only hits with weight >= STRONG drive severity and the
combinations; weaker hits only add to category scores.

Combinations (AI_SPEC section 4):
- PAYMENT_DEMAND + PHOTO_EXPOSURE_THREAT     -> sextortion >= 0.9, severity >= high
  ... + TIME_PRESSURE                          -> critical
- VIOLENCE_THREAT + (KNOWS_LOCATION | KNOWS_ROUTINE | WEAPON_MENTION) -> threat >= 0.9, critical
- BENIGN_QUOTE lowers scores (x0.7) and severity one level (never below low), never removes a hit,
  and sets `is_quote`.
- SELF_HARM_SIGNAL is critical on its own (AI_SPEC section 7 definition).
- BENIGN_BANTER is reported but has no effect here (fusion may use it).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Final

from app.ai.langid import LangId
from app.ai.lexicon import Entry, Lexicon
from app.ai.normalize import NormalizedText, latin_phonetic_key
from app.ai.reasons import REASON_SEVERITY, ReasonCode, Severity

STRONG: Final = 0.5
QUOTE_FACTOR: Final = 0.7
COMBO_FLOOR: Final = 0.9
R = ReasonCode
BENIGN: Final = frozenset({R.BENIGN_QUOTE, R.BENIGN_BANTER})


@dataclass(frozen=True, slots=True)
class Span:
    start: int  # in the ORIGINAL text
    end: int
    reason_code: ReasonCode | None
    entry_id: str
    signal: str | None = None


@dataclass(frozen=True, slots=True)
class RuleResult:
    categories: dict[str, float]
    reason_codes: tuple[ReasonCode, ...]
    spans: tuple[Span, ...]
    severity_hint: Severity
    is_quote: bool = False
    signals: tuple[str, ...] = ()
    combos: tuple[str, ...] = ()
    lexicon_version: str = ""
    unreviewed: bool = False
    strong_codes: frozenset[ReasonCode] = field(default_factory=frozenset)


@dataclass(frozen=True, slots=True)
class _Hit:
    entry: Entry
    start: int  # in norm
    end: int


def _match(entry: Entry, nt: NormalizedText) -> list[_Hit]:
    if entry.regex is not None:
        return [
            _Hit(entry, m.start(), m.end())
            for m in entry.regex.finditer(nt.norm)
            if m.end() > m.start()
        ]
    keys = tuple(latin_phonetic_key(p) for p in entry.phrase)
    n = len(entry.phrase)
    toks = nt.tokens
    hits: list[_Hit] = []
    for i in range(len(toks) - n + 1):
        window = toks[i : i + n]
        if all(
            t.text == p or t.key == k for t, p, k in zip(window, entry.phrase, keys, strict=True)
        ):
            hits.append(_Hit(entry, window[0].start, window[-1].end))
    return hits


def _inside_phone(h: _Hit, phones: list[tuple[int, int]]) -> bool:
    """Bare amount signals that overlap a phone number are digit groups, not money."""
    if h.entry.signal != "amount" or h.entry.reason_code is not None:
        return False
    return any(h.start < e and s < h.end for s, e in phones)


def combine(
    weights: dict[ReasonCode, float], cat_scores: dict[str, float]
) -> tuple[dict[str, float], Severity, bool, tuple[str, ...]]:
    """Pure combination logic over the strongest weight per reason code (table-tested)."""
    strong = {code for code, w in weights.items() if w >= STRONG}
    cats = dict(cat_scores)
    severity = max((REASON_SEVERITY[c] for c in strong), default=Severity.NONE)
    combos: list[str] = []

    if {R.PAYMENT_DEMAND, R.PHOTO_EXPOSURE_THREAT} <= strong:
        cats["sextortion"] = max(cats.get("sextortion", 0.0), COMBO_FLOOR)
        severity = max(severity, Severity.HIGH)
        combos.append("payment+exposure")
        if R.TIME_PRESSURE in strong:
            severity = Severity.CRITICAL
            combos.append("payment+exposure+deadline")
    if R.VIOLENCE_THREAT in strong and strong & {
        R.KNOWS_LOCATION,
        R.KNOWS_ROUTINE,
        R.WEAPON_MENTION,
    }:
        cats["threat"] = max(cats.get("threat", 0.0), COMBO_FLOOR)
        severity = Severity.CRITICAL
        combos.append("violence+specifics")

    is_quote = R.BENIGN_QUOTE in strong
    has_harm = bool(set(weights) - BENIGN)
    if is_quote and has_harm:
        cats = {k: v * QUOTE_FACTOR for k, v in cats.items()}
        severity = max(Severity(max(severity - 1, 0)), Severity.LOW)
        combos.append("quote-lowered")
    return cats, severity, is_quote, tuple(combos)


def apply_rules(nt: NormalizedText, lid: LangId, lexicon: Lexicon) -> RuleResult:
    hits: list[_Hit] = []
    for entry in lexicon.for_languages(lid.candidates):
        hits.extend(_match(entry, nt))
    phones = [(h.start, h.end) for h in hits if h.entry.signal == "phone_et"]
    hits = [h for h in hits if not _inside_phone(h, phones)]
    hits.sort(key=lambda h: (h.start, -h.end, h.entry.id))

    weights: dict[ReasonCode, float] = {}
    misses: dict[str, float] = {}  # per category: product of (1 - w), noisy-OR
    spans: list[Span] = []
    seen: set[tuple[int, int, str]] = set()
    order: list[ReasonCode] = []
    signals: list[str] = []
    for h in hits:
        e = h.entry
        if e.reason_code is not None:
            if e.reason_code not in weights:
                order.append(e.reason_code)
            weights[e.reason_code] = max(weights.get(e.reason_code, 0.0), e.weight)
            for cat in e.categories:
                misses[cat] = misses.get(cat, 1.0) * (1.0 - e.weight)
        if e.signal is not None and e.signal not in signals:
            signals.append(e.signal)
        s, t = nt.to_original(h.start, h.end)
        key = (s, t, e.id)
        if key not in seen:
            seen.add(key)
            spans.append(Span(s, t, e.reason_code, e.id, e.signal))

    cat_scores = {cat: round(1.0 - miss, 4) for cat, miss in misses.items()}
    cats, severity, is_quote, combos = combine(weights, cat_scores)
    return RuleResult(
        categories={k: round(v, 4) for k, v in cats.items() if v > 0},
        reason_codes=tuple(order),
        spans=tuple(spans),
        severity_hint=severity,
        is_quote=is_quote,
        signals=tuple(signals),
        combos=combos,
        lexicon_version=lexicon.version,
        unreviewed=lexicon.unreviewed,
        strong_codes=frozenset(c for c, w in weights.items() if w >= STRONG),
    )

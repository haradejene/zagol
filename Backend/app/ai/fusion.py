"""Fusion of rules, Stage-1, and optional Stage-2 results into a DetectResult (AI_SPEC section 8).

Weights: rules 0.35, stage1 0.30, stage2 0.35 (renormalized over whichever sources are present).
- Category score: weighted blend of rule score, calibrated Stage-1 probability, and Stage-2 score.
- Severity: max(rule hint, Stage-1 mapping, Stage-2 severity), subject to:
  * a `critical` from any source with confidence >= 0.5 stands and sets `needs_care=true`;
  * `is_quote_or_report` downgrades severity one level (not below `low`) unless rules show a
    direct threat.
- Confidence: calibrated agreement across active sources; never above the lowest source at
  `critical`. `abstain=true` when `confidence < 0.35` and there is no strong rule hit.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Final

from app.ai.langid import LangId
from app.ai.reasons import CATEGORIES, ReasonCode, Severity
from app.ai.rules import RuleResult
from app.ai.stage1 import Stage1Result
from app.ai.stage2 import Stage2Result

W_RULES: Final = 0.35
W_STAGE1: Final = 0.30
W_STAGE2: Final = 0.35
ABSTAIN_BELOW: Final = 0.35
HIGH_PROB: Final = 0.8
CRITICAL_MIN_CONF: Final = 0.5
SEVERE_CATS: Final = frozenset({"sextortion", "threat", "doxxing_threat"})
DIRECT_THREAT_CODES: Final = frozenset(
    {
        ReasonCode.VIOLENCE_THREAT,
        ReasonCode.PHOTO_EXPOSURE_THREAT,
        ReasonCode.SEXUAL_COERCION,
        ReasonCode.DOXXING_REVEAL,
        ReasonCode.KNOWS_LOCATION,
        ReasonCode.KNOWS_ROUTINE,
        ReasonCode.SELF_HARM_SIGNAL,
    }
)


@dataclass(frozen=True, slots=True)
class SpanOut:
    start: int
    end: int
    reason_code: str | None
    signal: str | None


@dataclass(frozen=True, slots=True)
class DangerFlags:
    self_harm: bool = False
    imminent_violence: bool = False


@dataclass(frozen=True, slots=True)
class DetectResult:
    categories: dict[str, float]
    severity: Severity
    confidence: float
    reason_codes: tuple[str, ...]
    spans: tuple[SpanOut, ...]
    language: str
    script: str
    is_quote_or_report: bool
    needs_care: bool
    abstain: bool
    sources_used: tuple[str, ...]
    model_versions: dict[str, str] = field(default_factory=dict)
    danger: DangerFlags | None = None


def stage1_severity(s1: Stage1Result) -> Severity:
    sev = Severity.NONE
    for cat in s1.flagged:
        p = s1.probabilities[cat]
        if cat in SEVERE_CATS and p >= HIGH_PROB:
            level = Severity.HIGH
        elif p >= 0.5:
            level = Severity.MEDIUM
        else:
            level = Severity.LOW
        sev = max(sev, level)
    return sev


def _downgrade(sev: Severity) -> Severity:
    return Severity(sev - 1) if sev > Severity.LOW else sev


def _stage2_confidence(s2: Stage2Result) -> float:
    base = max(s2.categories.values(), default=0.0)
    if s2.self_harm or s2.imminent_violence:
        base = max(base, 0.85)
    elif s2.severity > Severity.NONE and base == 0.0:
        base = 0.5
    if s2.uncertain:
        base *= 0.8
    return base


def fuse(
    rules: RuleResult,
    s1: Stage1Result | None,
    lid: LangId,
    versions: dict[str, str],
    s2: Stage2Result | None = None,
) -> DetectResult:
    w_total = (
        W_RULES + (W_STAGE1 if s1 is not None else 0.0) + (W_STAGE2 if s2 is not None else 0.0)
    )
    cats: dict[str, float] = {}
    for cat in CATEGORIES:
        total = W_RULES * rules.categories.get(cat, 0.0)
        if s1 is not None:
            total += W_STAGE1 * s1.probabilities.get(cat, 0.0)
        if s2 is not None:
            total += W_STAGE2 * s2.categories.get(cat, 0.0)
        cats[cat] = total / w_total

    r_sev = rules.severity_hint
    s1_sev = stage1_severity(s1) if s1 else Severity.NONE
    s2_sev = s2.severity if s2 else Severity.NONE
    if s2 is not None and s2.self_harm:
        s2_sev = Severity.CRITICAL

    direct_rule_threat = (not rules.is_quote) and bool(rules.strong_codes & DIRECT_THREAT_CODES)
    is_quote = rules.is_quote or (s2.is_quote_or_report if s2 is not None else False)

    if rules.is_quote:
        s1_sev = _downgrade(s1_sev)
    if s2 is not None and is_quote and not direct_rule_threat:
        s2_sev = _downgrade(s2_sev)
        if s2.is_quote_or_report and not rules.is_quote:
            s1_sev = _downgrade(s1_sev)
            r_sev = _downgrade(r_sev)

    # A `critical` from any source with confidence >= 0.5 stands; weaker `critical` downgrades.
    if (
        s2 is not None
        and s2_sev == Severity.CRITICAL
        and _stage2_confidence(s2) < CRITICAL_MIN_CONF
    ):
        s2_sev = Severity.HIGH

    severity = max(r_sev, s1_sev, s2_sev)

    top = max(cats, key=lambda c: cats[c])
    r_top = rules.categories.get(top, 0.0)
    scores: list[float] = [r_top]
    if s1 is not None:
        scores.append(s1.probabilities.get(top, 0.0))
    if s2 is not None:
        q_top = s2.categories.get(top, 0.0)
        if (s2.self_harm or s2.imminent_violence) and q_top == 0.0:
            q_top = 0.85
        scores.append(q_top)

    spread = max(scores) - min(scores)
    agree = 1.0 - spread
    harmful = severity > Severity.NONE or cats[top] >= 0.5
    evidence = max(scores) if harmful else 1.0 - max(scores)
    confidence = evidence * (0.5 + 0.5 * agree)
    if s2 is not None and s2.uncertain:
        confidence *= 0.85
    if severity == Severity.CRITICAL and len(scores) > 1:
        confidence = min(confidence, *scores)
    confidence = round(min(max(confidence, 0.0), 1.0), 4)

    # Reason codes: rules first, then any additional codes from Stage 2.
    merged_codes: list[str] = [str(c) for c in rules.reason_codes]
    seen_codes = set(merged_codes)
    if s2 is not None:
        for rc in s2.reason_codes:
            s = str(rc)
            if s not in seen_codes:
                seen_codes.add(s)
                merged_codes.append(s)

    # Spans: rules + Stage 2, deduplicated by (start, end, reason_code).
    merged_spans: list[SpanOut] = [
        SpanOut(sp.start, sp.end, sp.reason_code, sp.signal) for sp in rules.spans
    ]
    seen_span_keys = {(sp.start, sp.end, str(sp.reason_code)) for sp in rules.spans}
    if s2 is not None:
        for s2sp in s2.spans:
            k = (s2sp.start, s2sp.end, str(s2sp.reason_code))
            if k not in seen_span_keys:
                seen_span_keys.add(k)
                merged_spans.append(SpanOut(s2sp.start, s2sp.end, str(s2sp.reason_code), None))

    sources: list[str] = ["rules"]
    if s1 is not None:
        sources.append("stage1")
    if s2 is not None:
        sources.append("stage2")

    lang = lid.lang
    script = lid.script
    if s2 is not None and lang == "unknown" and s2.language != "unknown":
        lang = s2.language
    if s2 is not None and script == "none" and s2.script != "none":
        script = s2.script

    danger: DangerFlags | None = None
    if s2 is not None or ReasonCode.SELF_HARM_SIGNAL in rules.reason_codes:
        danger = DangerFlags(
            self_harm=(ReasonCode.SELF_HARM_SIGNAL in rules.reason_codes)
            or (s2.self_harm if s2 is not None else False),
            imminent_violence=(s2.imminent_violence if s2 is not None else False)
            or (
                severity == Severity.CRITICAL
                and bool(
                    rules.strong_codes
                    & {
                        ReasonCode.VIOLENCE_THREAT,
                        ReasonCode.WEAPON_MENTION,
                        ReasonCode.KNOWS_LOCATION,
                    }
                )
            ),
        )

    return DetectResult(
        categories={k: round(v, 4) for k, v in cats.items() if v >= 0.01},
        severity=severity,
        confidence=confidence,
        reason_codes=tuple(merged_codes),
        spans=tuple(merged_spans),
        language=lang,
        script=script,
        is_quote_or_report=is_quote,
        needs_care=severity == Severity.CRITICAL,
        abstain=confidence < ABSTAIN_BELOW
        and not rules.strong_codes
        and severity != Severity.CRITICAL,
        sources_used=tuple(sources),
        model_versions=dict(versions),
        danger=danger,
    )

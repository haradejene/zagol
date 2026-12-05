"""S9: table-driven fusion tests (AI_SPEC section 8)."""

from __future__ import annotations

import pytest

from app.ai.fusion import ABSTAIN_BELOW, W_RULES, W_STAGE1, W_STAGE2, fuse
from app.ai.langid import LangId
from app.ai.reasons import ReasonCode, Severity
from app.ai.rules import RuleResult
from app.ai.stage1 import Stage1Result
from app.ai.stage2 import Stage2Result

R = ReasonCode
S = Severity
LID_EN = LangId("latin", "en", False, 0.9, frozenset({"en"}), "function_words")


def _rules(
    cats: dict[str, float] | None = None,
    *,
    sev: Severity = S.NONE,
    codes: tuple[ReasonCode, ...] = (),
    strong: frozenset[ReasonCode] | None = None,
    is_quote: bool = False,
) -> RuleResult:
    return RuleResult(
        categories=cats or {},
        reason_codes=codes,
        spans=(),
        severity_hint=sev,
        is_quote=is_quote,
        strong_codes=frozenset(codes) if strong is None else strong,
    )


def _s1(probs: dict[str, float], flagged: tuple[str, ...] = ()) -> Stage1Result:
    all_p = {
        c: probs.get(c, 0.0)
        for c in (
            "sextortion",
            "threat",
            "harassment",
            "doxxing_threat",
            "stalking",
            "impersonation",
        )
    }
    return Stage1Result(
        probabilities=all_p,
        flagged=flagged,
        safe=1.0 - max(all_p.values()),
        raw=tuple(0.0 for _ in all_p),
        version="s1-test",
    )


def _s2(
    cats: dict[str, float] | None = None,
    *,
    sev: Severity = S.NONE,
    codes: tuple[ReasonCode, ...] = (),
    is_quote: bool = False,
    self_harm: bool = False,
    imminent: bool = False,
    uncertain: bool = False,
) -> Stage2Result:
    return Stage2Result(
        categories=cats or {},
        severity=sev,
        reason_codes=codes,
        spans=(),
        language="en",
        script="latin",
        is_quote_or_report=is_quote,
        self_harm=self_harm,
        imminent_violence=imminent,
        uncertain=uncertain,
        model="fake-fast",
        prompt_version="detect_v1-test",
    )


def test_category_weight_blending_and_renormalization() -> None:
    r = _rules({"sextortion": 0.8}, sev=S.HIGH, codes=(R.PHOTO_EXPOSURE_THREAT,))
    s1 = _s1({"sextortion": 0.6}, flagged=("sextortion",))
    s2 = _s2({"sextortion": 0.9}, sev=S.HIGH, codes=(R.PHOTO_EXPOSURE_THREAT,))

    all_three = fuse(r, s1, LID_EN, {}, s2=s2)
    expected_3 = round(W_RULES * 0.8 + W_STAGE1 * 0.6 + W_STAGE2 * 0.9, 4)
    assert all_three.categories["sextortion"] == pytest.approx(expected_3)
    assert all_three.sources_used == ("rules", "stage1", "stage2")

    no_s2 = fuse(r, s1, LID_EN, {}, s2=None)
    expected_r_s1 = round((W_RULES * 0.8 + W_STAGE1 * 0.6) / (W_RULES + W_STAGE1), 4)
    assert no_s2.categories["sextortion"] == pytest.approx(expected_r_s1)
    assert no_s2.sources_used == ("rules", "stage1")

    no_s1 = fuse(r, None, LID_EN, {}, s2=s2)
    expected_r_s2 = round((W_RULES * 0.8 + W_STAGE2 * 0.9) / (W_RULES + W_STAGE2), 4)
    assert no_s1.categories["sextortion"] == pytest.approx(expected_r_s2)
    assert no_s1.sources_used == ("rules", "stage2")


FUSION_TABLE: list[
    tuple[str, RuleResult, Stage1Result | None, Stage2Result | None, Severity, bool, bool]
] = [
    (
        "all-agree-critical",
        _rules(
            {"sextortion": 0.9},
            sev=S.CRITICAL,
            codes=(R.PAYMENT_DEMAND, R.PHOTO_EXPOSURE_THREAT, R.TIME_PRESSURE),
        ),
        _s1({"sextortion": 0.9}, flagged=("sextortion",)),
        _s2(
            {"sextortion": 0.95},
            sev=S.CRITICAL,
            codes=(R.PAYMENT_DEMAND, R.PHOTO_EXPOSURE_THREAT, R.TIME_PRESSURE),
            imminent=True,
        ),
        S.CRITICAL,
        True,
        False,
    ),
    (
        "s2-critical-strong-conf-stands-with-needs-care",
        _rules({}, sev=S.NONE),
        _s1({"threat": 0.2}),
        _s2({"threat": 0.85}, sev=S.CRITICAL, codes=(R.VIOLENCE_THREAT,), imminent=True),
        S.CRITICAL,
        True,
        False,
    ),
    (
        "s2-critical-weak-conf-downgrades-to-high",
        _rules({}, sev=S.NONE),
        _s1({"threat": 0.2}),
        _s2({"threat": 0.3}, sev=S.CRITICAL, uncertain=True),
        S.HIGH,
        False,
        True,
    ),
    (
        "quote-downgrades-when-no-direct-rule-threat",
        _rules({"harassment": 0.5}, sev=S.MEDIUM, codes=(R.INSULT_GENDERED,), strong=frozenset()),
        _s1({"harassment": 0.6}, flagged=("harassment",)),
        _s2(
            {"harassment": 0.6},
            sev=S.MEDIUM,
            codes=(R.INSULT_GENDERED, R.BENIGN_QUOTE),
            is_quote=True,
        ),
        S.LOW,
        False,
        False,
    ),
    (
        "direct-rule-threat-not-downgraded-by-s2-quote",
        _rules({"threat": 0.9}, sev=S.CRITICAL, codes=(R.VIOLENCE_THREAT, R.KNOWS_LOCATION)),
        _s1({"threat": 0.85}, flagged=("threat",)),
        _s2({"threat": 0.8}, sev=S.HIGH, is_quote=True),
        S.CRITICAL,
        True,
        False,
    ),
    (
        "ambiguous-low-confidence-abstains",
        _rules({}, sev=S.NONE, strong=frozenset()),
        _s1({"harassment": 0.45}),
        _s2({"harassment": 0.2}, sev=S.LOW, uncertain=True),
        S.LOW,
        False,
        True,
    ),
]


@pytest.mark.parametrize(
    ("r", "s1", "s2", "exp_sev", "exp_care", "exp_abstain"),
    [row[1:] for row in FUSION_TABLE],
    ids=[row[0] for row in FUSION_TABLE],
)
def test_fusion_table(
    r: RuleResult,
    s1: Stage1Result | None,
    s2: Stage2Result | None,
    exp_sev: Severity,
    exp_care: bool,
    exp_abstain: bool,
) -> None:
    res = fuse(r, s1, LID_EN, {}, s2=s2)
    assert res.severity == exp_sev
    assert res.needs_care is exp_care
    assert res.abstain is exp_abstain
    if exp_abstain:
        assert res.confidence < ABSTAIN_BELOW


def test_critical_confidence_never_exceeds_lowest_source() -> None:
    r = _rules({"threat": 0.9}, sev=S.CRITICAL, codes=(R.VIOLENCE_THREAT, R.KNOWS_LOCATION))
    s1 = _s1({"threat": 0.15})
    s2 = _s2({"threat": 0.95}, sev=S.CRITICAL, codes=(R.VIOLENCE_THREAT,))
    res = fuse(r, s1, LID_EN, {}, s2=s2)
    assert res.severity == S.CRITICAL
    assert res.needs_care is True
    assert res.confidence <= 0.15

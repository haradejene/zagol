"""S7: rule engine (AI_SPEC section 4). Table-driven combination tests, language-independent
signals and spans mapped back to the original text. All messages are synthetic."""

from __future__ import annotations

import pytest

from app.ai.langid import identify
from app.ai.lexicon import Lexicon, load_lexicon
from app.ai.normalize import normalize
from app.ai.reasons import ReasonCode, Severity
from app.ai.rules import COMBO_FLOOR, QUOTE_FACTOR, RuleResult, apply_rules, combine

R = ReasonCode
S = Severity


@pytest.fixture(scope="module")
def lexicon() -> Lexicon:
    return load_lexicon(include_proposed=False)


def run(text: str, lexicon: Lexicon) -> RuleResult:
    nt = normalize(text)
    return apply_rules(nt, identify(nt), lexicon)


# ---- combine(): pure, table-driven

COMBINE_TABLE: list[tuple[str, dict[ReasonCode, float], dict[str, float], Severity, list[str]]] = [
    # (id, weights, expected category floors, expected severity, expected combos)
    ("nothing", {}, {}, S.NONE, []),
    ("payment-alone", {R.PAYMENT_DEMAND: 0.8}, {}, S.MEDIUM, []),
    ("exposure-alone", {R.PHOTO_EXPOSURE_THREAT: 0.85}, {}, S.HIGH, []),
    ("payment+exposure", {R.PAYMENT_DEMAND: 0.8, R.PHOTO_EXPOSURE_THREAT: 0.85},
     {"sextortion": COMBO_FLOOR}, S.HIGH, ["payment+exposure"]),
    ("payment+exposure+deadline",
     {R.PAYMENT_DEMAND: 0.8, R.PHOTO_EXPOSURE_THREAT: 0.85, R.TIME_PRESSURE: 0.7},
     {"sextortion": COMBO_FLOOR}, S.CRITICAL, ["payment+exposure", "payment+exposure+deadline"]),
    ("deadline-without-combo", {R.PAYMENT_DEMAND: 0.8, R.TIME_PRESSURE: 0.7}, {}, S.MEDIUM, []),
    ("weak-payment-no-combo", {R.PAYMENT_DEMAND: 0.4, R.PHOTO_EXPOSURE_THREAT: 0.85},
     {}, S.HIGH, []),
    ("weak-deadline-stays-high",
     {R.PAYMENT_DEMAND: 0.8, R.PHOTO_EXPOSURE_THREAT: 0.85, R.TIME_PRESSURE: 0.3},
     {"sextortion": COMBO_FLOOR}, S.HIGH, ["payment+exposure"]),
    ("violence-alone", {R.VIOLENCE_THREAT: 0.9}, {}, S.HIGH, []),
    ("violence+location", {R.VIOLENCE_THREAT: 0.9, R.KNOWS_LOCATION: 0.85},
     {"threat": COMBO_FLOOR}, S.CRITICAL, ["violence+specifics"]),
    ("violence+routine", {R.VIOLENCE_THREAT: 0.9, R.KNOWS_ROUTINE: 0.8},
     {"threat": COMBO_FLOOR}, S.CRITICAL, ["violence+specifics"]),
    ("violence+weapon", {R.VIOLENCE_THREAT: 0.9, R.WEAPON_MENTION: 0.6},
     {"threat": COMBO_FLOOR}, S.CRITICAL, ["violence+specifics"]),
    ("weak-violence+weapon", {R.VIOLENCE_THREAT: 0.4, R.WEAPON_MENTION: 0.6}, {}, S.MEDIUM, []),
    ("self-harm", {R.SELF_HARM_SIGNAL: 0.7}, {}, S.CRITICAL, []),
    ("banter-no-effect", {R.INSULT_GENDERED: 0.7, R.BENIGN_BANTER: 0.3}, {}, S.LOW, []),
    ("quote-alone", {R.BENIGN_QUOTE: 0.6}, {}, S.NONE, []),
    ("quote-lowers-combo", {R.PAYMENT_DEMAND: 0.8, R.PHOTO_EXPOSURE_THREAT: 0.85,
                            R.BENIGN_QUOTE: 0.6},
     {"sextortion": COMBO_FLOOR * QUOTE_FACTOR}, S.MEDIUM, ["payment+exposure", "quote-lowered"]),
    ("quote-never-below-low", {R.INSULT_GENDERED: 0.7, R.BENIGN_QUOTE: 0.6}, {}, S.LOW,
     ["quote-lowered"]),
    ("quote-critical-to-high", {R.SELF_HARM_SIGNAL: 0.7, R.BENIGN_QUOTE: 0.6}, {}, S.HIGH,
     ["quote-lowered"]),
]  # fmt: skip


@pytest.mark.parametrize(
    ("weights", "floors", "severity", "combos"),
    [row[1:] for row in COMBINE_TABLE],
    ids=[row[0] for row in COMBINE_TABLE],
)
def test_combine_table(
    weights: dict[ReasonCode, float], floors: dict[str, float], severity: Severity,
    combos: list[str],
) -> None:  # fmt: skip
    cats, sev, is_quote, got_combos = combine(weights, {})
    assert sev == severity
    assert list(got_combos) == combos
    assert is_quote == (weights.get(R.BENIGN_QUOTE, 0) >= 0.5)
    for cat, floor in floors.items():
        assert cats[cat] == pytest.approx(floor)
    if not floors:
        assert all(v < COMBO_FLOOR * QUOTE_FACTOR for v in cats.values())


def test_quote_scales_scores_and_never_removes_categories() -> None:
    cats, *_ = combine({R.INSULT_GENDERED: 0.7, R.BENIGN_QUOTE: 0.6}, {"harassment": 0.7})
    assert cats == {"harassment": pytest.approx(0.7 * QUOTE_FACTOR)}


def test_combine_keeps_higher_existing_score() -> None:
    cats, *_ = combine({R.PAYMENT_DEMAND: 0.8, R.PHOTO_EXPOSURE_THREAT: 0.9}, {"sextortion": 0.97})
    assert cats["sextortion"] == 0.97


# ---- end to end on the shipped English and common rules


def test_sextortion_with_deadline_is_critical(lexicon: Lexicon) -> None:
    res = run("Pay me 5000 birr or I will POST your ph0t0s. You have 24 hours.", lexicon)
    assert {R.PAYMENT_DEMAND, R.PHOTO_EXPOSURE_THREAT, R.TIME_PRESSURE} <= res.strong_codes
    assert res.severity_hint == S.CRITICAL
    assert res.categories["sextortion"] >= COMBO_FLOOR
    assert {"currency", "amount"} <= set(res.signals)
    assert res.lexicon_version == lexicon.version
    assert not res.unreviewed


def test_violence_with_location_is_critical(lexicon: Lexicon) -> None:
    res = run("I know where you live. I'm going to hurt you.", lexicon)
    assert res.severity_hint == S.CRITICAL
    assert "violence+specifics" in res.combos


def test_quoted_threat_is_lowered_not_removed(lexicon: Lexicon) -> None:
    res = run("My ex said: I will kill you", lexicon)
    assert res.is_quote
    assert R.VIOLENCE_THREAT in res.reason_codes
    assert res.severity_hint == S.MEDIUM


def test_price_alone_does_not_escalate(lexicon: Lexicon) -> None:
    res = run("The dress costs 1500 birr", lexicon)
    assert res.severity_hint == S.NONE
    assert not res.strong_codes
    assert {"currency", "amount"} <= set(res.signals)


def test_send_nudes_is_coercion_not_exposure(lexicon: Lexicon) -> None:
    res = run("send nudes", lexicon)
    assert R.SEXUAL_COERCION in res.reason_codes
    assert R.PHOTO_EXPOSURE_THREAT not in res.reason_codes


def test_benign_message_has_no_hits(lexicon: Lexicon) -> None:
    res = run("See you at the library tomorrow afternoon", lexicon)
    assert res.reason_codes == ()
    assert res.severity_hint == S.NONE


# ---- language-independent signals (synthetic numbers and domains)


@pytest.mark.parametrize(
    ("text", "signal", "matched"),
    [
        ("call 0911 22 33 44 now", "phone_et", "0911 22 33 44"),
        ("number +251 911223344", "phone_et", "+251 911223344"),
        ("alt 0711-223344", "phone_et", "0711-223344"),
        ("go to https://example.org/x", "url", "https://example.org/x"),
        ("t.me/someone_synthetic", "url", "t.me/someone_synthetic"),
        ("via telebirr", "currency", "telebirr"),
        ("CBE Birr only", "currency", "cbe birr"),
        ("ብር ስጪ", "currency", "ብር"),
        ("it is 25,000", "amount", "25,000"),
        ("only 5k", "amount", "5k"),
        ("about 1.5k", "amount", "1.5k"),
    ],
)
def test_signals(lexicon: Lexicon, text: str, signal: str, matched: str) -> None:
    res = run(text, lexicon)
    got = [text[s.start : s.end].lower() for s in res.spans if s.signal == signal]
    assert matched.lower() in got, (got, res.spans)


def test_amount_ignores_short_fragments_and_phone_groups(lexicon: Lexicon) -> None:
    for text in ("call 0911 22 33 44 at 12", "call 0911 223344", "+251 911 223 344"):
        res = run(text, lexicon)
        assert [s for s in res.spans if s.signal == "amount"] == [], text
        assert "phone_et" in res.signals, text


# ---- spans map back to the ORIGINAL text


def test_spans_point_at_original_text(lexicon: Lexicon) -> None:
    text = "  Hey\u200b!! S3ND   5000 Birr NOWWW or I will POST your ph0t0s"
    res = run(text, lexicon)
    by_id = {s.entry_id: text[s.start : s.end] for s in res.spans}
    assert by_id["eng-pay-demand-001"] == "S3ND   5000 Birr"
    assert by_id["common-amount-currency-001"] == "5000 Birr"
    assert by_id["eng-photo-threat-001"] == "POST your ph0t0s"
    for s in res.spans:
        assert 0 <= s.start < s.end <= len(text)
        assert text[s.start : s.end] == text[s.start : s.end].strip()


def test_ethiopic_currency_span_in_original(lexicon: Lexicon) -> None:
    text = "ዐሁን 500 ብር"
    res = run(text, lexicon)
    spans = {text[s.start : s.end] for s in res.spans if s.signal == "currency"}
    assert spans == {"ብር"}

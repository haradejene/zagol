"""S7: script and language ID (AI_SPEC section 3). Ethiopic strings are single syllables or
synthetic syllable runs, not phrases; no local-language text is invented."""

from __future__ import annotations

from app.ai.langid import ETHIOPIC_LANGS, LATIN_LANGS, CharNgramNB, detect_script, identify
from app.ai.normalize import normalize


def test_detect_script() -> None:
    assert detect_script("hello there")[0] == "latin"
    assert detect_script("ሀለመሰ")[0] == "ethiopic"
    assert detect_script("ሀለመሰ hello")[0] == "mixed"
    assert detect_script("12345 !!")[0] == "none"


def test_english_by_function_words() -> None:
    lid = identify(normalize("I know where you are and you will pay"))
    assert (lid.script, lid.lang, lid.basis) == ("latin", "en", "function_words")
    assert lid.confidence >= 0.7
    assert lid.candidates == frozenset({"en"})


def test_unknown_latin_widens_to_all_latin_languages() -> None:
    lid = identify(normalize("zorbak quelmi tavu"))  # pseudo-words
    assert lid.lang == "unknown"
    assert lid.candidates == LATIN_LANGS


def test_ethiopic_prior_widens_to_am_and_ti() -> None:
    lid = identify(normalize("ሀለመሰ ረቀበ"))
    assert (lid.lang, lid.basis) == ("am", "prior")
    assert lid.candidates == ETHIOPIC_LANGS


def test_tigrinya_orthographic_cue() -> None:
    lid = identify(normalize("ቐለመ ሰረ"))  # U+1250 QHA row
    assert (lid.lang, lid.basis) == ("ti", "orthography")
    assert lid.candidates == ETHIOPIC_LANGS  # still below the widening threshold


def test_mixed_runs_every_lexicon() -> None:
    lid = identify(normalize("send ብር now ሀለመ"))
    assert lid.mixed
    assert lid.candidates == ETHIOPIC_LANGS | LATIN_LANGS


def test_no_letters() -> None:
    lid = identify(normalize("500 !!"))
    assert lid.script == "none"
    assert lid.candidates == ETHIOPIC_LANGS | LATIN_LANGS


def test_char_ngram_model_trains_predicts_and_round_trips() -> None:
    # Synthetic labels over synthetic strings: proves the mechanics, not any language.
    samples = [("xaxa xoxa", "en"), ("xoxo xaxo", "en"), ("qiqu quqi", "om"), ("quqiq qiq", "om")]
    model = CharNgramNB().train(samples)
    assert model.predict("xaxo")[0] == "en"
    again = CharNgramNB.from_json(model.to_json())
    assert again.predict("quqi") == model.predict("quqi")
    lid = identify(normalize("qiqu quqi qiq"), model)
    assert (lid.lang, lid.basis) == ("om", "model")

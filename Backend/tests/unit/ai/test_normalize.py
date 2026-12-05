"""S7: normalization (AI_SPEC section 2). All inputs are synthetic.

- Golden fixtures per script (Latin/English, Latin with Oromo-style apostrophes using invented
  pseudo-words, Ge'ez, mixed).
- Homophone folding checked against the Unicode Ethiopic chart via `unicodedata.name`.
- Hypothesis: idempotent, total (never raises), span maps are consistent and round-trip.
"""

from __future__ import annotations

import unicodedata

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.ai.normalize import HOMOPHONE_FAMILIES, VOWEL_ORDERS, latin_phonetic_key, normalize

GOLDEN: list[tuple[str, str, str]] = [
    # (script, input, expected norm)
    ("latin", "Pleeease S3ND 5000 Birr!!", "pleease send 5000 birr!!"),
    ("latin", "ph0t0s   n00ds\tbirr100 100birr", "photos noods birr100 100birr"),
    ("latin", "Café  RÉSUMÉ naïve", "cafe resume naive"),
    ("latin", "zero\u200bwidth\u202eflip\u2066x", "zerowidthflipx"),
    # Oromo-style apostrophe variants; pseudo-words, not real vocabulary.
    (
        "latin-apostrophe",
        "qa\u2019xo ba\u2018lu ko`ri da\u00b4mo ze\u02bcle",
        "qa'xo ba'lu ko'ri da'mo ze'le",
    ),
    # Ge'ez: punctuation and homophone folding
    # (HHA/XA->HA, PHARYNGEAL A->GLOTTAL A, SZA->SA, TZA->TSA).
    ("ethiopic", "ሐሎ፡ዐለም።", "ሀሎ አለም."),
    ("ethiopic", "ሠላ ፀሐይ ኀይል", "ሰላ ጸሀይ ሀይል"),
    ("ethiopic", "ሰላም  ለዓለም", "ሰላም ለኣለም"),  # ዓ (PHARYNGEAL AA) -> ኣ (GLOTTAL AA)
    # Mixed script: each part normalized by its own rules.
    ("mixed", "SEND ብር 500 ዐሁን!!!", "send ብር 500 አሁን!!!"),
]


@pytest.mark.parametrize(("script", "text", "expected"), GOLDEN, ids=[g[0] for g in GOLDEN])
def test_golden_fixtures(script: str, text: str, expected: str) -> None:
    assert normalize(text).norm == expected


def test_leet_only_inside_words() -> None:
    assert normalize("s3nd 5000 5ex 0k b4").norm == "send 5000 5ex 0k b4"


def test_repeat_collapse_keeps_doubles_and_digits() -> None:
    assert normalize("noooo good 10000").norm == "noo good 10000"


# ---- homophone folding against the Unicode chart

_ORDER_SUFFIX = ("A", "U", "I", "AA", "EE", "E", "O")  # Unicode names for vowel orders 1..7
_CANON = {"HH": "H", "X": "H", "SZ": "S", "PHARYNGEAL ": "GLOTTAL ", "TZ": "TS"}


def _cons(cp: int, order: int) -> str:
    name = unicodedata.name(chr(cp))
    prefix, suffix = "ETHIOPIC SYLLABLE ", _ORDER_SUFFIX[order]
    assert name.startswith(prefix), name
    assert name.endswith(suffix), name
    return name[len(prefix) : len(name) - len(suffix)]


@pytest.mark.parametrize(("base", "target"), sorted(HOMOPHONE_FAMILIES.items()))
def test_homophone_folding_matches_unicode_chart(base: int, target: int) -> None:
    for order in range(VOWEL_ORDERS):
        src, dst = base + order, target + order
        src_cons, dst_cons = _cons(src, order), _cons(dst, order)
        # The chart names confirm the family (e.g. HHU -> HU, PHARYNGEAL I -> GLOTTAL I).
        assert _CANON[src_cons] == dst_cons, (hex(src), src_cons, dst_cons)
        assert normalize(chr(src)).norm == chr(dst)
        assert normalize(chr(dst)).norm == chr(dst)  # canonical rows are untouched


def test_folding_leaves_other_rows_and_the_eighth_order_alone() -> None:
    for cp in (0x1230, 0x1208, 0x1260, 0x1270, 0x1218, 0x1217, 0x1287, 0x12D7):
        ch = chr(cp)
        assert normalize(ch).norm == ch, hex(cp)


# ---- spans


def test_to_original_maps_through_every_step() -> None:
    text = "  Hey\u200b, S3ND 5000 Birr NOWWW"
    nt = normalize(text)
    for word, orig in (("send", "S3ND"), ("5000 birr", "5000 Birr"), ("noww", "NOWWW")):
        i = nt.norm.index(word)
        s, e = nt.to_original(i, i + len(word))
        assert text[s:e] == orig


def test_to_original_rejects_bad_spans() -> None:
    nt = normalize("abc")
    for bad in ((0, 0), (2, 1), (-1, 2), (0, 4)):
        with pytest.raises(ValueError, match="out of range"):
            nt.to_original(*bad)


def test_phonetic_key_uses_variant_file() -> None:
    # Structural rules only (doubled vowels, ph->f); pseudo-words.
    assert latin_phonetic_key("phaab") == latin_phonetic_key("fab")


# ---- properties

_ALPHABET = st.sampled_from(
    list("abcxyzABCXYZ0134579 \t\n.,!'`\u2019")
    + ["\u0301", "\u0308", "\u200b", "\u200d", "\u202e", "\ufeff", "é", "Ö", "İ"]
    + [chr(c) for c in (0x1200, 0x1210, 0x1280, 0x1230, 0x1220, 0x12A0, 0x12D0, 0x1338, 0x1340,
                        0x1250, 0x1361, 0x1362, 0x135F, 0x1369)]
)  # fmt: skip
_TEXT = st.one_of(st.text(_ALPHABET, max_size=60), st.text(max_size=40))


@settings(max_examples=400, deadline=None)
@given(_TEXT)
def test_idempotent(text: str) -> None:
    once = normalize(text).norm
    assert normalize(once).norm == once


@settings(max_examples=300, deadline=None)
@given(_TEXT)
def test_span_maps_are_consistent(text: str) -> None:
    nt = normalize(text)
    assert len(nt.src_start) == len(nt.src_end) == len(nt.norm)
    for s, e in zip(nt.src_start, nt.src_end, strict=True):
        assert 0 <= s < e <= len(text)
    assert list(nt.src_start) == sorted(nt.src_start)
    assert nt.norm == nt.norm.strip(" ")
    assert "  " not in nt.norm


@settings(max_examples=300, deadline=None)
@given(st.text(_ALPHABET, max_size=60))
def test_tokens_round_trip_to_original(text: str) -> None:
    nt = normalize(text)
    for tok in nt.tokens:
        assert nt.norm[tok.start : tok.end] == tok.text
        s, e = nt.to_original(tok.start, tok.end)
        # The span covers the token; a combining mark that NFC-clusters with a preceding
        # non-word character shares its source range, so containment (not equality) is the contract.
        assert tok.text in normalize(text[s:e]).norm, (text, tok)


@pytest.mark.parametrize("text", ["S3ND   5000 Birr", "Pleeeease\u200b now", "ሐሎ፡ዐለም።", "Café ok"])
def test_tokens_round_trip_exactly_on_ordinary_text(text: str) -> None:
    nt = normalize(text)
    for tok in nt.tokens:
        s, e = nt.to_original(tok.start, tok.end)
        assert normalize(text[s:e]).norm == tok.text

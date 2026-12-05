"""Text normalization (AI_SPEC section 2). Deterministic and pure: no I/O except the variant file.

`normalize(text) -> NormalizedText(original, norm, tokens, src_start, src_end)`.
Every character of `norm` keeps the half-open range of `original` it came from, so a match
`norm[s:e]` maps back to `original[src_start[s]:src_end[e-1]]` (`to_original`).

Steps (order matters for idempotency):
1. NFC per starter cluster; drop zero-width and bidi controls.
2. Ge'ez punctuation: U+1361 word separator -> space, U+1362 full stop -> ".".
3. Ge'ez homophone folding over the 7 vowel orders: HA (U+1200, U+1210, U+1280) -> U+1200;
   SA (U+1230, U+1220) -> U+1230; A (U+12A0, U+12D0) -> U+12A0; TSA (U+1338, U+1340) -> U+1338.
4. Latin: lowercase, strip combining diacritics, apostrophe variants -> "'", digit-for-letter
   (0o 1i 3e 4a 5s 7t) only for digits with a letter on *both* sides inside a token (so "s3nd" ->
   "send" but "5000birr" and "birr100" keep their numbers), runs of >2 identical letters -> 2.
5. Whitespace runs collapse to one space; leading/trailing space is removed.
Tokens carry a Latin-script Amharic phonetic key (`latin_phonetic_key`, data-driven).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Final

import yaml

# Bump when any step below changes output; Stage-1 manifests record it.
NORMALIZATION_VERSION: Final = "1"

VARIANTS_FILE: Final = (
    Path(__file__).resolve().parents[2] / "data" / "lexicon" / "variants" / "amh_latn.yaml"
)

_INVISIBLE: Final = frozenset(
    chr(cp)
    for cp in (
        0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF, 0x00AD,  # zero-width, word joiner, BOM, soft hyphen
        0x200E, 0x200F, 0x061C,  # LRM, RLM, ALM
        0x202A, 0x202B, 0x202C, 0x202D, 0x202E,  # embeddings and overrides
        0x2066, 0x2067, 0x2068, 0x2069,  # isolates
    )
)  # fmt: skip
_GEEZ_PUNCT: Final = {"፡": " ", "።": "."}
# family base -> canonical base; each family covers 7 vowel orders (offsets 0..6).
HOMOPHONE_FAMILIES: Final[dict[int, int]] = {
    0x1210: 0x1200, 0x1280: 0x1200,  # HHA, XA -> HA
    0x1220: 0x1230,                  # SZA -> SA
    0x12D0: 0x12A0,                  # PHARYNGEAL A -> GLOTTAL A
    0x1340: 0x1338,                  # TZA -> TSA
}  # fmt: skip
VOWEL_ORDERS: Final = 7
_FOLD: Final[dict[str, str]] = {
    chr(base + k): chr(target + k)
    for base, target in HOMOPHONE_FAMILIES.items()
    for k in range(VOWEL_ORDERS)
}
# right/left single quote, grave, acute, modifier letter apostrophe -> ASCII apostrophe
_APOSTROPHES: Final = dict.fromkeys("\u2019\u2018`\u00b4\u02bc", "'")
_LEET: Final = {"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t"}
_COMBINING_RANGES: Final = (
    (0x0300, 0x036F), (0x1AB0, 0x1AFF), (0x1DC0, 0x1DFF), (0x20D0, 0x20FF), (0xFE20, 0xFE2F),
)  # fmt: skip


def is_ethiopic(ch: str) -> bool:
    cp = ord(ch)
    return (
        0x1200 <= cp <= 0x137F
        or 0x1380 <= cp <= 0x139F
        or 0x2D80 <= cp <= 0x2DDF
        or 0xAB00 <= cp <= 0xAB2F
    )


def _is_diacritic(ch: str) -> bool:
    cp = ord(ch)
    return any(lo <= cp <= hi for lo, hi in _COMBINING_RANGES)


def _is_word_char(ch: str) -> bool:
    return ch.isalnum() or ch == "'" or (is_ethiopic(ch) and unicodedata.category(ch)[0] in "LM")


@dataclass(frozen=True, slots=True)
class Token:
    text: str
    start: int  # in norm
    end: int
    key: str  # phonetic key (== text for non-Latin tokens)


@dataclass(frozen=True, slots=True)
class NormalizedText:
    original: str
    norm: str
    src_start: tuple[int, ...]
    src_end: tuple[int, ...]
    tokens: tuple[Token, ...] = field(default=())

    def to_original(self, start: int, end: int) -> tuple[int, int]:
        """Map a half-open span of `norm` to the covering span of `original`."""
        if not 0 <= start < end <= len(self.norm):
            raise ValueError("span out of range")
        return self.src_start[start], self.src_end[end - 1]


class _U:
    """One output character and the half-open range of the original it covers."""

    __slots__ = ("ch", "e", "s")

    def __init__(self, ch: str, s: int, e: int) -> None:
        self.ch, self.s, self.e = ch, s, e


def _units_nfc(text: str) -> list[_U]:
    """NFC applied per starter cluster, so every output char keeps its source range."""
    units: list[_U] = []
    i = 0
    while i < len(text):
        j = i + 1
        while j < len(text) and unicodedata.combining(text[j]):
            j += 1
        units.extend(_U(ch, i, j) for ch in unicodedata.normalize("NFC", text[i:j]))
        i = j
    return units


def _drop(units: list[_U], idx: int) -> None:
    """Remove units[idx], extending a neighbour so the original range stays covered."""
    gone = units.pop(idx)
    if idx > 0:
        units[idx - 1].e = max(units[idx - 1].e, gone.e)
    elif units:
        units[0].s = min(units[0].s, gone.s)


def _expand(units: list[_U], table: dict[str, str]) -> list[_U]:
    out: list[_U] = []
    for u in units:
        out.extend(_U(c, u.s, u.e) for c in table.get(u.ch, u.ch))
    return out


def _recompose(units: list[_U]) -> list[_U]:
    out: list[_U] = []
    i = 0
    while i < len(units):
        j = i + 1
        while j < len(units) and unicodedata.combining(units[j].ch):
            j += 1
        group = units[i:j]
        s, e = min(u.s for u in group), max(u.e for u in group)
        out.extend(_U(c, s, e) for c in unicodedata.normalize("NFC", "".join(u.ch for u in group)))
        i = j
    return out


def _latin(units: list[_U]) -> list[_U]:
    out: list[_U] = []
    for u in units:
        if is_ethiopic(u.ch):
            out.append(u)
            continue
        for c in unicodedata.normalize("NFD", u.ch.lower()):
            if not _is_diacritic(c):
                out.append(_U(_APOSTROPHES.get(c, c), u.s, u.e))
    return _recompose(out)


def _leet(units: list[_U]) -> list[_U]:
    n = len(units)
    i = 0
    while i < n:
        if not _is_word_char(units[i].ch):
            i += 1
            continue
        j = i
        while j < n and _is_word_char(units[j].ch):
            j += 1
        letters = [k for k in range(i, j) if units[k].ch.isalpha() and not is_ethiopic(units[k].ch)]
        if letters:
            for k in range(letters[0] + 1, letters[-1]):
                units[k].ch = _LEET.get(units[k].ch, units[k].ch)
        i = j
    return units


def _collapse_repeats(units: list[_U]) -> list[_U]:
    i = 2
    while i < len(units):
        c = units[i].ch
        if c.isalpha() and not is_ethiopic(c) and c == units[i - 1].ch == units[i - 2].ch:
            _drop(units, i)
        else:
            i += 1
    return units


def _whitespace(units: list[_U]) -> list[_U]:
    for u in units:
        if u.ch.isspace():
            u.ch = " "
    i = 0
    while i < len(units):
        if units[i].ch == " " and (i == 0 or units[i - 1].ch == " "):
            _drop(units, i)
        else:
            i += 1
    if units and units[-1].ch == " ":
        _drop(units, len(units) - 1)
    return units


@lru_cache(maxsize=4)
def _variant_rules(path: str) -> tuple[tuple[re.Pattern[str], str], ...]:
    p = Path(path)
    if not p.is_file():
        return ()
    data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    return tuple((re.compile(r["pattern"]), str(r["replace"])) for r in data.get("rules", []))


def latin_phonetic_key(token: str, variants_path: Path = VARIANTS_FILE) -> str:
    """Fold Latin-script Amharic spelling variants (ordered regex substitutions from data)."""
    key = token
    for pattern, repl in _variant_rules(str(variants_path)):
        key = pattern.sub(repl, key)
    return key


def _tokens(norm: str) -> Iterable[Token]:
    i = 0
    n = len(norm)
    while i < n:
        if not _is_word_char(norm[i]):
            i += 1
            continue
        j = i
        while j < n and _is_word_char(norm[j]):
            j += 1
        text = norm[i:j].strip("'")
        if text:
            s = i + norm[i:j].index(text)
            latin = any("a" <= c <= "z" for c in text)
            yield Token(text, s, s + len(text), latin_phonetic_key(text) if latin else text)
        i = j


def normalize(text: str) -> NormalizedText:
    units = _units_nfc(text)
    for idx in range(len(units) - 1, -1, -1):
        if units[idx].ch in _INVISIBLE:
            _drop(units, idx)
    units = _expand(units, _GEEZ_PUNCT)
    units = _expand(units, _FOLD)
    units = _latin(units)
    units = _leet(units)
    units = _collapse_repeats(units)
    units = _whitespace(units)
    norm = "".join(u.ch for u in units)
    return NormalizedText(
        original=text,
        norm=norm,
        src_start=tuple(u.s for u in units),
        src_end=tuple(u.e for u in units),
        tokens=tuple(_tokens(norm)),
    )

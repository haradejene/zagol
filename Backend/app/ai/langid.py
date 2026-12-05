"""Language and script ID (AI_SPEC section 3).

- Script by Unicode range over letters: ethiopic, latin, mixed, or none.
- Ethiopic -> am | ti. With a trained char-n-gram model (`CharNgramNB`, bundled JSON) it is used;
  otherwise a prior (am) plus one orthographic cue: the QHA/QHWA rows (U+1250-U+125D) occur in
  Tigrinya, not Amharic (needs native review). Confidence stays modest without a model.
- Latin -> en | om | am-Latn via function-word lists (data/lexicon/function_words.yaml; only English
  is filled until native lists are reviewed) or a trained model; otherwise `unknown`.
- Low confidence never fails: `candidates` widens to every plausible language so the rule engine
  runs all their lexicons.
"""

from __future__ import annotations

import json
import math
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Final

import yaml

from app.ai.normalize import NormalizedText, is_ethiopic

FUNCTION_WORDS_FILE: Final = (
    Path(__file__).resolve().parents[2] / "data" / "lexicon" / "function_words.yaml"
)
TIGRINYA_CUES: Final = frozenset(chr(c) for c in range(0x1250, 0x125E))
SCRIPT_MAJORITY: Final = 0.85
WIDEN_BELOW: Final = 0.7
ETHIOPIC_LANGS: Final = frozenset({"am", "ti"})
LATIN_LANGS: Final = frozenset({"en", "om", "am-Latn"})


@dataclass(frozen=True, slots=True)
class LangId:
    script: str  # ethiopic | latin | mixed | none
    lang: str  # am | am-Latn | om | ti | en | unknown
    mixed: bool
    confidence: float
    candidates: frozenset[str]  # languages whose lexicons should run
    basis: str  # model | function_words | orthography | prior | none


class CharNgramNB:
    """Multinomial Naive Bayes over character n-grams with add-one smoothing. Tiny and JSON-able."""

    def __init__(self, n: int = 3) -> None:
        self.n = n
        self.counts: dict[str, Counter[str]] = {}
        self.totals: dict[str, int] = {}
        self.docs: Counter[str] = Counter()
        self.vocab: set[str] = set()

    def _grams(self, text: str) -> Iterable[str]:
        padded = f" {text} "
        return (padded[i : i + self.n] for i in range(max(0, len(padded) - self.n + 1)))

    def train(self, samples: Iterable[tuple[str, str]]) -> CharNgramNB:
        for text, label in samples:
            grams = Counter(self._grams(text))
            self.counts.setdefault(label, Counter()).update(grams)
            self.docs[label] += 1
            self.vocab.update(grams)
        self.totals = {k: sum(v.values()) for k, v in self.counts.items()}
        return self

    def predict(self, text: str) -> tuple[str, float]:
        if not self.counts:
            raise ValueError("untrained model")
        grams = list(self._grams(text))
        v = len(self.vocab) + 1
        total_docs = sum(self.docs.values())
        scores = {
            label: math.log(self.docs[label] / total_docs)
            + sum(math.log((c.get(g, 0) + 1) / (self.totals[label] + v)) for g in grams)
            for label, c in self.counts.items()
        }
        best = max(scores, key=lambda k: scores[k])
        m = max(scores.values())
        z = sum(math.exp(s - m) for s in scores.values())
        return best, 1.0 / z

    def to_json(self) -> str:
        return json.dumps({"n": self.n, "docs": self.docs, "counts": self.counts}, sort_keys=True)

    @classmethod
    def from_json(cls, raw: str) -> CharNgramNB:
        data = json.loads(raw)
        model = cls(int(data["n"]))
        model.docs = Counter(data["docs"])
        model.counts = {k: Counter(v) for k, v in data["counts"].items()}
        model.totals = {k: sum(v.values()) for k, v in model.counts.items()}
        model.vocab = {g for c in model.counts.values() for g in c}
        return model


@lru_cache(maxsize=2)
def function_words(path: str = str(FUNCTION_WORDS_FILE)) -> dict[str, frozenset[str]]:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    return {
        lang: frozenset(str(w) for w in data.get(lang, {}).get("words", []))
        for lang in ("en", "om", "am-Latn")
    }


def detect_script(text: str) -> tuple[str, int, int]:
    eth = sum(1 for c in text if is_ethiopic(c) and c.isalpha())
    lat = sum(1 for c in text if "a" <= c <= "z")
    total = eth + lat
    if total == 0:
        return "none", 0, 0
    if eth / total >= SCRIPT_MAJORITY:
        return "ethiopic", eth, lat
    if lat / total >= SCRIPT_MAJORITY:
        return "latin", eth, lat
    return "mixed", eth, lat


def _ethiopic(text: str, model: CharNgramNB | None) -> tuple[str, float, str]:
    eth_text = "".join(c for c in text if is_ethiopic(c) or c == " ")
    if model is not None and set(model.counts) & ETHIOPIC_LANGS:
        label, p = model.predict(eth_text)
        if label in ETHIOPIC_LANGS:
            return label, p, "model"
    if any(c in TIGRINYA_CUES for c in text):
        return "ti", 0.6, "orthography"
    return "am", 0.55, "prior"


def _latin(nt: NormalizedText, model: CharNgramNB | None) -> tuple[str, float, str]:
    words = [t.text for t in nt.tokens if any("a" <= c <= "z" for c in t.text)]
    if model is not None and set(model.counts) & LATIN_LANGS:
        label, p = model.predict(" ".join(words))
        if label in LATIN_LANGS:
            return label, p, "model"
    if not words:
        return "unknown", 0.0, "none"
    lists = function_words()
    hits = {lang: sum(w in lst for w in words) / len(words) for lang, lst in lists.items() if lst}
    if hits:
        best = max(hits, key=lambda k: hits[k])
        if hits[best] >= 0.15 and len(words) >= 3:
            return best, min(0.95, 0.55 + hits[best]), "function_words"
    return "unknown", 0.3, "none"


def identify(nt: NormalizedText, model: CharNgramNB | None = None) -> LangId:
    script, eth, lat = detect_script(nt.norm)
    if script == "none":
        return LangId("none", "unknown", False, 0.0, ETHIOPIC_LANGS | LATIN_LANGS, "none")
    if script == "ethiopic":
        lang, conf, basis = _ethiopic(nt.norm, model)
        cands = frozenset({lang}) if conf >= WIDEN_BELOW else ETHIOPIC_LANGS
        return LangId(script, lang, False, conf, cands, basis)
    if script == "latin":
        lang, conf, basis = _latin(nt, model)
        cands = frozenset({lang}) if conf >= WIDEN_BELOW and lang != "unknown" else LATIN_LANGS
        return LangId(script, lang, False, conf, cands, basis)
    # Mixed (code-switching): report the majority script's language, run both sides' lexicons.
    e_lang, e_conf, e_basis = _ethiopic(nt.norm, model)
    l_lang, l_conf, l_basis = _latin(nt, model)
    lang, conf, basis = (e_lang, e_conf, e_basis) if eth >= lat else (l_lang, l_conf, l_basis)
    return LangId(script, lang, True, min(conf, 0.6), ETHIOPIC_LANGS | LATIN_LANGS, basis)

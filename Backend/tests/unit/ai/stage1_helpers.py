"""Tiny hand-made Stage-1 artifacts for tests (numpy only; no training, synthetic numbers)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
from nacl.signing import SigningKey

from app.ai.normalize import NORMALIZATION_VERSION
from app.ai.reasons import CATEGORIES, ReasonCode
from app.ai.stage1 import ANALYZER, NGRAM_RANGE, char_wb_ngrams
from scripts.export_stage1 import export

GOLDEN_TEXTS = ("i will post your photos", "send 5000 birr", "hello there", "", "ሀሎ አለም")


def tiny_params(seed: int = 3) -> dict[str, Any]:
    rng = np.random.default_rng(seed)
    grams = sorted({g for t in GOLDEN_TEXTS for g in char_wb_ngrams(t)} | {" zz", "qq "})
    n, c, r = len(grams), len(CATEGORIES), len(ReasonCode)
    return {
        "version": "s1-test",
        "classes": list(CATEGORIES),
        "analyzer": ANALYZER,
        "ngram_range": list(NGRAM_RANGE),
        "ngrams": grams,
        "idf": (1 + rng.random(n) * 3).tolist(),
        "coef": rng.normal(0, 2, (c, n)).tolist(),
        "rule_features": [str(x) for x in ReasonCode],
        "rule_coef": rng.normal(0, 1, (c, r)).tolist(),
        "intercept": rng.normal(-1, 0.5, c).tolist(),
        "platt_a": (0.5 + rng.random(c)).tolist(),
        "platt_b": rng.normal(0, 0.3, c).tolist(),
        "thresholds": [0.5] * c,
        "normalization_version": NORMALIZATION_VERSION,
        "lexicon_version": "test",
        "dataset": {"sha": "test", "rows": 0, "draft": True, "splits": {}},
    }


def build_tiny(out: Path, key: SigningKey | None = None) -> SigningKey:
    key = key or SigningKey.generate()
    inputs = [(t, ["PAYMENT_DEMAND"] if "birr" in t else []) for t in GOLDEN_TEXTS]
    export(tiny_params(), out, key, inputs, created_at="2026-01-01T00:00:00+00:00")
    return key

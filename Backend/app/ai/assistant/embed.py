"""Local embeddings for KB retrieval (AI_SPEC 15). Nothing leaves the server.

- `FastEmbedder`: fastembed ONNX `paraphrase-multilingual-MiniLM-L12-v2` (384 d, ~0.22 GB, covers
  Amharic script poorly but Latin-script languages well; TODO: evaluate on Amharic/Oromo queries).
  Loaded lazily; the model is downloaded once into the fastembed cache.
- `HashingEmbedder`: deterministic char n-gram feature hashing (384 d). No download; used in tests
  and as a dev fallback. Weaker semantics, so it has its own similarity threshold.

Vectors are L2-normalised so cosine similarity is a dot product. Each embedder has a `name`; the
index stores it per chunk and retrieval only compares vectors from the same embedder.
"""

from __future__ import annotations

import hashlib
import math
import re
import threading
import unicodedata
from collections.abc import Sequence
from typing import Any, Final, Protocol

DIM: Final = 384
FASTEMBED_MODEL: Final = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
HASHING_NAME: Final = "hashing-v1-384"


class Embedder(Protocol):
    name: str
    dim: int
    default_threshold: float

    def embed(self, texts: Sequence[str]) -> list[list[float]]: ...


def _normalise(vec: Sequence[float]) -> list[float]:
    n = math.sqrt(sum(v * v for v in vec))
    return [float(v) / n for v in vec] if n else [0.0] * len(vec)


def cosine(a: Sequence[float], b: Sequence[float]) -> float:
    return float(sum(x * y for x, y in zip(a, b, strict=True)))


_WORD = re.compile(r"\w+", re.UNICODE)
_STOP: Final = frozenset(
    [
        "a",
        "an",
        "and",
        "are",
        "be",
        "can",
        "do",
        "does",
        "for",
        "from",
        "how",
        "i",
        "if",
        "in",
        "is",
        "it",
        "me",
        "my",
        "of",
        "on",
        "or",
        "so",
        "that",
        "the",
        "to",
        "what",
        "when",
        "where",
        "who",
        "will",
        "with",
        "you",
        "your",
    ]
)


class HashingEmbedder:
    """Signed feature hashing over words and char 4-grams (sublinear tf)."""

    name = HASHING_NAME
    dim = DIM
    default_threshold = 0.15

    def _features(self, text: str) -> dict[int, float]:
        norm = unicodedata.normalize("NFKC", text).casefold()
        counts: dict[int, float] = {}
        words = [w for w in _WORD.findall(norm) if w not in _STOP]
        feats = [f"w:{w}" for w in words]
        for w in words:
            padded = f" {w} "
            feats += [f"c:{padded[i : i + 4]}" for i in range(max(1, len(padded) - 3))]
        for f in feats:
            h = int.from_bytes(hashlib.blake2b(f.encode(), digest_size=8).digest(), "big")
            idx, sign = h % DIM, 1.0 if (h >> 63) & 1 else -1.0
            weight = 2.0 if f.startswith("w:") else 1.0
            counts[idx] = counts.get(idx, 0.0) + sign * weight
        return counts

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        out = []
        for t in texts:
            vec = [0.0] * DIM
            for idx, v in self._features(t).items():
                vec[idx] = math.copysign(math.log1p(abs(v)), v)
            out.append(_normalise(vec))
        return out


class FastEmbedder:
    name = FASTEMBED_MODEL
    dim = DIM
    default_threshold = 0.45  # TODO: calibrate on the assistant benchmark (S18)

    def __init__(self, model: str = FASTEMBED_MODEL) -> None:
        self.name = model
        self._model: Any = None
        self._lock = threading.Lock()

    def _get(self) -> Any:
        with self._lock:
            if self._model is None:
                from fastembed import TextEmbedding  # heavy import; only when used

                self._model = TextEmbedding(model_name=self.name)
            return self._model

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return [_normalise(list(map(float, v))) for v in self._get().embed(list(texts))]


def build_embedder(model: str) -> Embedder:
    """`model` from settings (`EMBEDDINGS_MODEL`): empty or a fastembed name -> FastEmbedder."""
    if model in ("hashing", HASHING_NAME):
        return HashingEmbedder()
    return FastEmbedder(model or FASTEMBED_MODEL)

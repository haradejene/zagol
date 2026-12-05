"""Stage-1 classifier: reference inference (AI_SPEC section 5).

This is the normative implementation of the algorithm in `docs/STAGE1_INFERENCE.md`; the browser
(JS) port must produce the same probabilities within 1e-3 on `golden_vectors.json`.

Pipeline: normalized text -> char n-grams (word-bounded, 2..5) -> TF-IDF (sublinear tf, smooth idf,
L2) ++ rule flags -> per-class linear score (int8 weights x scale) -> per-class Platt sigmoid.

Artifacts (`models/stage1/`): manifest.json (+ manifest.sig, Ed25519 over its exact bytes),
vocab.json, idf.json, coef.json, intercept.json, calibration.json, golden_vectors.json.
Loading verifies the signature and every file's sha256 before any weight is used.
"""

from __future__ import annotations

import base64
import hashlib
import json
import math
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from nacl.exceptions import BadSignatureError
from nacl.signing import VerifyKey

ANALYZER: Final = "char_wb_v1"
NGRAM_RANGE: Final = (2, 5)
MODEL_FILES: Final = (
    "vocab.json",
    "idf.json",
    "coef.json",
    "intercept.json",
    "calibration.json",
    "golden_vectors.json",
)
PUBLIC_KEY_FILE: Final = "signing_key.pub"  # dev/test only; prod pins STAGE1_PUBLIC_KEY


class Stage1Error(Exception):
    """The artifact is missing, tampered with or inconsistent."""


def char_wb_ngrams(norm: str, lo: int = NGRAM_RANGE[0], hi: int = NGRAM_RANGE[1]) -> list[str]:
    """Word-bounded character n-grams over code points.

    Words are split on U+0020 (normalized text has single spaces). Each word is padded with one
    space on both sides; every n-gram with lo <= n <= hi that fits is emitted, shortest first.
    """
    out: list[str] = []
    for word in norm.split(" "):
        if not word:
            continue
        w = f" {word} "
        size = len(w)
        for n in range(lo, hi + 1):
            if size < n:
                break
            out.extend(w[i : i + n] for i in range(size - n + 1))
    return out


def sigmoid(x: float) -> float:
    if x >= 0:
        return 1.0 / (1.0 + math.exp(-x))
    e = math.exp(x)
    return e / (1.0 + e)


@dataclass(frozen=True, slots=True)
class Stage1Result:
    probabilities: dict[str, float]  # calibrated, per class
    flagged: tuple[str, ...]  # classes at or above their tuned threshold
    safe: float  # 1 - max(probability)
    raw: tuple[float, ...]  # linear scores before calibration (for parity checks)
    version: str


@dataclass(frozen=True, slots=True)
class Stage1Model:
    version: str
    classes: tuple[str, ...]
    index: dict[str, int]  # n-gram -> feature index
    idf: tuple[float, ...]
    weights: tuple[tuple[float, ...], ...]  # per class, dequantized (q * scale)
    rule_features: tuple[str, ...]
    rule_weights: tuple[tuple[float, ...], ...]  # per class x rule feature
    intercept: tuple[float, ...]
    platt_a: tuple[float, ...]
    platt_b: tuple[float, ...]
    thresholds: tuple[float, ...]
    manifest: dict[str, Any]

    def tfidf(self, norm: str) -> list[tuple[int, float]]:
        """Sparse L2-normalized TF-IDF vector, sorted by feature index."""
        counts = Counter(i for g in char_wb_ngrams(norm) if (i := self.index.get(g)) is not None)
        vec = sorted((i, (1.0 + math.log(c)) * self.idf[i]) for i, c in counts.items())
        length = math.sqrt(sum(v * v for _, v in vec))
        return [(i, v / length) for i, v in vec] if length > 0 else []

    def scores(self, norm: str, rule_codes: frozenset[str]) -> tuple[float, ...]:
        x = self.tfidf(norm)
        flags = [1.0 if r in rule_codes else 0.0 for r in self.rule_features]
        out: list[float] = []
        for c in range(len(self.classes)):
            w, rw = self.weights[c], self.rule_weights[c]
            z = self.intercept[c]
            for i, v in x:  # ascending index order
                z += w[i] * v
            for r, f in enumerate(flags):
                z += rw[r] * f
            out.append(z)
        return tuple(out)

    def predict(self, norm: str, rule_codes: frozenset[str] = frozenset()) -> Stage1Result:
        raw = self.scores(norm, rule_codes)
        probs = {
            cls: sigmoid(self.platt_a[c] * raw[c] + self.platt_b[c])
            for c, cls in enumerate(self.classes)
        }
        flagged = tuple(c for k, c in enumerate(self.classes) if probs[c] >= self.thresholds[k])
        return Stage1Result(
            probs, flagged, 1.0 - max(probs.values(), default=0.0), raw, self.version
        )


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def bundle_digest(files: dict[str, dict[str, Any]]) -> str:
    """Digest over the sorted `name:sha256` lines of the model files (manifest `sha256`)."""
    lines = "".join(f"{name}:{files[name]['sha256']}\n" for name in sorted(files))
    return _sha256(lines.encode())


def key_id(public_key: bytes) -> str:
    return _sha256(public_key)[:16]


def verify_manifest(manifest_bytes: bytes, signature_b64: str, public_key: bytes) -> None:
    try:
        VerifyKey(public_key).verify(manifest_bytes, base64.b64decode(signature_b64, validate=True))
    except (BadSignatureError, ValueError) as exc:
        raise Stage1Error("manifest signature invalid") from exc


def read_bundle(root: Path, public_key: bytes) -> dict[str, bytes]:
    """Read and verify every artifact file; returns raw bytes by name (manifest included)."""
    try:
        manifest_bytes = (root / "manifest.json").read_bytes()
        signature = (root / "manifest.sig").read_text(encoding="ascii").strip()
    except OSError as exc:
        raise Stage1Error("artifact missing") from exc
    verify_manifest(manifest_bytes, signature, public_key)
    manifest = json.loads(manifest_bytes)
    raw = {"manifest.json": manifest_bytes, "manifest.sig": signature.encode()}
    for name, meta in manifest["files"].items():
        data = (root / name).read_bytes()
        if _sha256(data) != meta["sha256"] or len(data) != meta["size"]:
            raise Stage1Error(f"{name}: hash mismatch")
        raw[name] = data
    if bundle_digest(manifest["files"]) != manifest["sha256"]:
        raise Stage1Error("bundle digest mismatch")
    return raw


def model_from_files(raw: dict[str, bytes]) -> Stage1Model:
    manifest = json.loads(raw["manifest.json"])
    vocab = json.loads(raw["vocab.json"])["ngrams"]
    idf = json.loads(raw["idf.json"])["idf"]
    coef = json.loads(raw["coef.json"])
    intercept = json.loads(raw["intercept.json"])["intercept"]
    cal = json.loads(raw["calibration.json"])
    classes = tuple(manifest["classes"])
    n = len(vocab)
    if coef["n_features"] != n or len(idf) != n or tuple(coef["classes"]) != classes:
        raise Stage1Error("artifact shapes disagree")
    q = base64.b64decode(coef["q_b64"])
    if len(q) != n * len(classes):
        raise Stage1Error("coef size mismatch")
    signed = [b - 256 if b > 127 else b for b in q]  # int8, row-major (class, feature)
    weights = tuple(
        tuple(v * coef["scale"][c] for v in signed[c * n : (c + 1) * n])
        for c in range(len(classes))
    )
    return Stage1Model(
        version=manifest["version"],
        classes=classes,
        index={g: i for i, g in enumerate(vocab)},
        idf=tuple(float(x) for x in idf),
        weights=weights,
        rule_features=tuple(coef["rule_features"]),
        rule_weights=tuple(tuple(float(x) for x in row) for row in coef["rule_coef"]),
        intercept=tuple(float(x) for x in intercept),
        platt_a=tuple(float(x) for x in cal["a"]),
        platt_b=tuple(float(x) for x in cal["b"]),
        thresholds=tuple(float(x) for x in cal["thresholds"]),
        manifest=manifest,
    )


def load_stage1(root: Path, public_key: bytes) -> tuple[Stage1Model, dict[str, bytes]]:
    raw = read_bundle(root, public_key)
    return model_from_files(raw), raw

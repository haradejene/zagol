"""Export Stage-1 for the browser and the server (AI_SPEC section 5). numpy + PyNaCl only.

Reads `models/stage1/build/params.json` (from `scripts/train_stage1.py`) and writes to
`models/stage1/`: vocab.json, idf.json, coef.json (int8 per class with a scale; rule weights stay
float), intercept.json, calibration.json, golden_vectors.json, manifest.json, manifest.sig
(base64 Ed25519 over the exact manifest bytes) and signing_key.pub (base64, for dev verification;
prod pins STAGE1_PUBLIC_KEY). Fails if the gzipped bundle is >= 1.5 MB.

Signing key: --key-file PATH (base64 of a 32-byte Ed25519 seed; keep it out of the repo) or
--ephemeral-key (dev/CI: a throwaway key; only the public half is written).

Usage: python -m scripts.export_stage1 --ephemeral-key
"""

from __future__ import annotations

import argparse
import base64
import contextlib
import gzip
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
from nacl.signing import SigningKey

from app.ai.normalize import normalize
from app.ai.stage1 import MODEL_FILES, PUBLIC_KEY_FILE, bundle_digest, model_from_files

SIZE_LIMIT = 1_500_000
GOLDEN_EXTRA = ("", "a", "ok", "hello there", "ሀለመ ሰላም", "s3nd 5000 birr now", "x" * 300)


def _dump(obj: Any) -> bytes:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode()


def quantize(row: list[float]) -> tuple[float, bytes]:
    w = np.asarray(row, dtype=np.float64)
    peak = float(np.abs(w).max()) if w.size else 0.0
    scale = peak / 127.0 if peak > 0 else 1.0
    q = np.clip(np.rint(w / scale), -127, 127).astype(np.int8)
    return scale, q.tobytes()


def build_files(params: dict[str, Any]) -> dict[str, bytes]:
    scales, blobs = zip(*(quantize(r) for r in params["coef"]), strict=True)
    r6 = lambda xs: [round(float(x), 6) for x in xs]  # noqa: E731
    return {
        "vocab.json": _dump(
            {
                "ngrams": params["ngrams"],
                "analyzer": params["analyzer"],
                "ngram_range": params["ngram_range"],
            }
        ),
        "idf.json": _dump({"idf": r6(params["idf"])}),
        "coef.json": _dump(
            {
                "classes": params["classes"],
                "n_features": len(params["ngrams"]),
                "scale": [float(s) for s in scales],
                "dtype": "int8",
                "layout": "row-major class x feature",
                "q_b64": base64.b64encode(b"".join(blobs)).decode(),
                "rule_features": params["rule_features"],
                "rule_coef": [r6(r) for r in params["rule_coef"]],
            }
        ),
        "intercept.json": _dump({"intercept": r6(params["intercept"])}),
        "calibration.json": _dump(
            {
                "method": "platt",
                "a": r6(params["platt_a"]),
                "b": r6(params["platt_b"]),
                "thresholds": params["thresholds"],
            }
        ),
    }


def _manifest(params: dict[str, Any], files: dict[str, bytes], created_at: str) -> dict[str, Any]:
    meta = {n: {"sha256": hashlib.sha256(b).hexdigest(), "size": len(b)} for n, b in files.items()}
    return {
        "name": "zagol-stage1",
        "version": params["version"],
        "created_at": created_at,
        "classes": params["classes"],
        "normalization_version": params["normalization_version"],
        "lexicon_version": params["lexicon_version"],
        "analyzer": params["analyzer"],
        "ngram_range": params["ngram_range"],
        "files": meta,
        "sha256": bundle_digest(meta),
        "size": sum(len(b) for b in files.values()),
        "training_data": {"source": "synthetic", **params["dataset"]},
    }


def golden(
    files: dict[str, bytes], params: dict[str, Any], inputs: list[tuple[str, list[str]]]
) -> list[dict[str, Any]]:
    """Expected outputs computed by the reference implementation on the exported weights."""
    stub = _dump({"version": params["version"], "classes": params["classes"]})
    model = model_from_files({**files, "manifest.json": stub})
    out = []
    for norm, codes in inputs:
        res = model.predict(norm, frozenset(codes))
        out.append(
            {
                "norm": norm,
                "rule_codes": sorted(codes),
                "raw": list(res.raw),
                "probabilities": res.probabilities,
            }
        )
    return out


def golden_inputs(data: Path | None, limit: int = 40) -> list[tuple[str, list[str]]]:
    from app.ai.langid import identify
    from app.ai.lexicon import load_lexicon
    from app.ai.rules import apply_rules

    texts = list(GOLDEN_EXTRA)
    if data and data.is_file():
        rows = [json.loads(x) for x in data.read_text("utf-8").splitlines() if x.strip()]
        texts += [r["text"] for r in rows if r.get("split") == "test"][:limit]
    lex = load_lexicon(include_proposed=False)
    out = []
    for t in texts:
        nt = normalize(t)
        out.append(
            (nt.norm, sorted(str(c) for c in apply_rules(nt, identify(nt), lex).reason_codes))
        )
    return out


def export(
    params: dict[str, Any],
    out: Path,
    key: SigningKey,
    inputs: list[tuple[str, list[str]]],
    created_at: str | None = None,
) -> dict[str, Any]:
    files = build_files(params)
    files["golden_vectors.json"] = _dump(
        {"tolerance": 1e-3, "vectors": golden(files, params, inputs)}
    )
    assert set(files) == set(MODEL_FILES)  # noqa: S101 - build invariant
    manifest = _manifest(
        params, files, created_at or datetime.now(UTC).isoformat(timespec="seconds")
    )
    manifest_bytes = json.dumps(manifest, indent=2, sort_keys=True).encode()
    out.mkdir(parents=True, exist_ok=True)
    for name, data in files.items():
        (out / name).write_bytes(data)
    (out / "manifest.json").write_bytes(manifest_bytes)
    (out / "manifest.sig").write_text(base64.b64encode(key.sign(manifest_bytes).signature).decode())
    (out / PUBLIC_KEY_FILE).write_text(base64.b64encode(bytes(key.verify_key)).decode())
    gz = sum(len(gzip.compress(b, mtime=0)) for b in [*files.values(), manifest_bytes])
    return {
        "version": params["version"],
        "raw_bytes": manifest["size"],
        "gzip_bytes": gz,
        "features": len(params["ngrams"]),
        "golden": len(inputs),
    }


def quantization_drift(params: dict[str, Any], inputs: list[tuple[str, list[str]]]) -> float:
    """Max |p_float - p_int8| over the golden inputs (reported; informs the 1e-3 parity budget)."""
    from scripts.train_stage1 import model_from_params

    files = build_files(params)
    stub = _dump({"version": params["version"], "classes": params["classes"]})
    q, f = model_from_files({**files, "manifest.json": stub}), model_from_params(params)
    drift = 0.0
    for norm, codes in inputs:
        pq, pf = q.predict(norm, frozenset(codes)), f.predict(norm, frozenset(codes))
        drift = max(
            drift, *(abs(pq.probabilities[c] - pf.probabilities[c]) for c in pq.probabilities)
        )
    return drift


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--params", type=Path, default=Path("models/stage1/build/params.json"))
    ap.add_argument("--out", type=Path, default=Path("models/stage1"))
    ap.add_argument(
        "--golden-data", type=Path, default=Path("data/benchmark/drafts/synthetic-en-v1.jsonl")
    )
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--key-file", type=Path)
    g.add_argument("--ephemeral-key", action="store_true")
    a = ap.parse_args()
    key = (
        SigningKey.generate()
        if a.ephemeral_key
        else SigningKey(base64.b64decode(a.key_file.read_text().strip()))
    )
    params = json.loads(a.params.read_text("utf-8"))
    inputs = golden_inputs(a.golden_data)
    info = export(params, a.out, key, inputs)
    with contextlib.suppress(ImportError):  # needs the train group
        info["quantization_drift"] = quantization_drift(params, inputs)
    print(json.dumps(info))
    if info["gzip_bytes"] >= SIZE_LIMIT:
        raise SystemExit(f"bundle too large: {info['gzip_bytes']} bytes gzipped >= {SIZE_LIMIT}")


if __name__ == "__main__":
    main()

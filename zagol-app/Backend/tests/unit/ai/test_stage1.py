"""S8: Stage-1 reference inference, artifact signing/verification, golden vectors, training run."""

from __future__ import annotations

import base64
import gzip
import json
import math
from pathlib import Path

import pytest
from nacl.signing import SigningKey

from app.ai.stage1 import Stage1Error, char_wb_ngrams, load_stage1, sigmoid
from scripts.export_stage1 import SIZE_LIMIT, quantize
from tests.unit.ai.stage1_helpers import build_tiny


def test_char_wb_ngrams_spec_examples() -> None:
    assert char_wb_ngrams("ab") == [" a", "ab", "b ", " ab", "ab ", " ab "]
    assert char_wb_ngrams("a  b") == [" a", "a ", " a ", " b", "b ", " b "]
    assert char_wb_ngrams("") == []
    ha, lo = chr(0x1200), chr(0x120E)  # code points, not bytes
    assert char_wb_ngrams(ha + lo)[:3] == [" " + ha, ha + lo, lo + " "]


def test_sigmoid_is_stable() -> None:
    assert sigmoid(0) == 0.5
    assert sigmoid(-800) == 0.0
    assert sigmoid(800) == 1.0


def test_quantize_bounds() -> None:
    scale, raw = quantize([0.0, 1.27, -2.54])
    assert scale == pytest.approx(0.02)
    q = [b - 256 if b > 127 else b for b in raw]
    assert q == [0, 64, -127]  # numpy rint: round half to even (63.5 -> 64)


def _golden_check(root: Path, key: SigningKey) -> int:
    model, _ = load_stage1(root, bytes(key.verify_key))
    golden = json.loads((root / "golden_vectors.json").read_text("utf-8"))
    for v in golden["vectors"]:
        res = model.predict(v["norm"], frozenset(v["rule_codes"]))
        for cls, p in v["probabilities"].items():
            assert abs(res.probabilities[cls] - p) <= golden["tolerance"]
        for a, b in zip(res.raw, v["raw"], strict=True):
            assert abs(a - b) <= golden["tolerance"]
    return len(golden["vectors"])


def test_golden_vectors_reproduce_and_tfidf_is_l2(tmp_path: Path) -> None:
    key = build_tiny(tmp_path)
    assert _golden_check(tmp_path, key) == 5
    model, _ = load_stage1(tmp_path, bytes(key.verify_key))
    vec = model.tfidf("i will post your photos")
    assert math.isclose(math.sqrt(sum(v * v for _, v in vec)), 1.0)
    assert [i for i, _ in vec] == sorted(i for i, _ in vec)
    assert model.tfidf("") == []


def test_signature_and_hashes_are_enforced(tmp_path: Path) -> None:
    key = build_tiny(tmp_path)
    pub = bytes(key.verify_key)
    with pytest.raises(Stage1Error, match="signature"):
        load_stage1(tmp_path, bytes(SigningKey.generate().verify_key))

    coef = tmp_path / "coef.json"
    original = coef.read_bytes()
    coef.write_bytes(original.replace(b'"int8"', b'"int9"'))
    with pytest.raises(Stage1Error, match="hash mismatch"):
        load_stage1(tmp_path, pub)
    coef.write_bytes(original)

    manifest = tmp_path / "manifest.json"
    manifest.write_bytes(manifest.read_bytes().replace(b"s1-test", b"s1-evil"))
    with pytest.raises(Stage1Error, match="signature"):
        load_stage1(tmp_path, pub)


def test_missing_artifact(tmp_path: Path) -> None:
    with pytest.raises(Stage1Error, match="missing"):
        load_stage1(tmp_path, bytes(SigningKey.generate().verify_key))


def test_manifest_fields(tmp_path: Path) -> None:
    build_tiny(tmp_path)
    m = json.loads((tmp_path / "manifest.json").read_text("utf-8"))
    for key in (
        "name",
        "version",
        "sha256",
        "size",
        "created_at",
        "classes",
        "normalization_version",
        "lexicon_version",
    ):
        assert key in m
    assert m["training_data"]["source"] == "synthetic"
    assert base64.b64decode((tmp_path / "manifest.sig").read_text())


def test_bootstrap_training_end_to_end(tmp_path: Path) -> None:
    """generate -> train -> export: goldens reproduce, size target met, signed, report is DRAFT."""
    pytest.importorskip("sklearn")
    from scripts.export_stage1 import export, golden_inputs
    from scripts.generate_synthetic import generate, write_outputs
    from scripts.train_stage1 import train, write_report

    rows, briefs = generate(seed=11, samples=1)
    data, _ = write_outputs(rows, briefs, "t", tmp_path / "drafts", tmp_path / "review")
    dicts = [json.loads(x) for x in data.read_text("utf-8").splitlines()]
    params, metrics = train(dicts, max_features=5000, version="s1-pytest")
    report = write_report(metrics, tmp_path / "eval", "stage1-bootstrap-pytest")
    assert "DRAFT / SYNTHETIC BOOTSTRAP" in report.read_text("utf-8")
    assert {
        "critical_recall",
        "hard_negative_false_alarm_rate",
        "abstain_rate",
        "latency_ms_p95",
    } <= set(metrics["pipeline"])

    key = SigningKey.generate()
    info = export(params, tmp_path / "model", key, golden_inputs(data, limit=20))
    assert info["gzip_bytes"] < SIZE_LIMIT
    assert _golden_check(tmp_path / "model", key) > 20
    bundle = b"".join(p.read_bytes() for p in (tmp_path / "model").glob("*.json"))
    assert len(gzip.compress(bundle)) < SIZE_LIMIT

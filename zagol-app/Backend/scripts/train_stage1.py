"""Train the Stage-1 classifier (AI_SPEC section 5) and write a metrics report (section 13).

char n-gram TF-IDF (`app.ai.stage1.char_wb_ngrams`, 2..5, sublinear tf, smooth idf, L2, max 20k)
++ rule flags -> one-vs-rest logistic regression (L2, class_weight=balanced) -> per-class Platt
calibration on the `val` split -> per-class thresholds tuned for recall >= 0.90 on `val`.
Splits come from the data (`split` field, assigned per scenario family), never random rows.

Needs the `train` dependency group (scikit-learn). Output:
- models/stage1/build/params.json   float parameters for `scripts/export_stage1.py`
- reports/eval/stage1-<date>.md/.json metrics (labelled DRAFT/SYNTHETIC when trained on drafts)

Usage: python -m scripts.train_stage1 --allow-drafts [--data PATH.jsonl]
"""

from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import math
import statistics
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
from scipy import sparse
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression

from app.ai.fusion import fuse
from app.ai.langid import identify
from app.ai.lexicon import load_lexicon
from app.ai.normalize import NORMALIZATION_VERSION, normalize
from app.ai.reasons import CATEGORIES, ReasonCode, Severity
from app.ai.rules import apply_rules
from app.ai.stage1 import ANALYZER, NGRAM_RANGE, Stage1Model, char_wb_ngrams

RULE_FEATURES = tuple(str(c) for c in ReasonCode)
RECALL_TARGET = 0.90
MIN_THRESHOLD = 0.3  # below this, recall tuning only buys false alarms


def load_rows(path: Path, allow_drafts: bool) -> list[dict[str, Any]]:
    rows = [json.loads(line) for line in path.read_text("utf-8").splitlines() if line.strip()]
    for r in rows:
        if r.get("source") != "synthetic":
            raise SystemExit(f"{r.get('id')}: only synthetic data may be used (hard rule 1)")
        if r.get("status") != "approved" and not allow_drafts:
            raise SystemExit("draft rows found: pass --allow-drafts for a bootstrap run")
    return [r for r in rows if r.get("text")]


def _analyzer(s: str) -> list[str]:
    return char_wb_ngrams(s)


def featurize(rows: list[dict[str, Any]], lexicon: Any) -> tuple[list[str], np.ndarray]:
    norms, flags = [], np.zeros((len(rows), len(RULE_FEATURES)))
    for k, r in enumerate(rows):
        nt = normalize(r["text"])
        norms.append(nt.norm)
        codes = {str(c) for c in apply_rules(nt, identify(nt), lexicon).reason_codes}
        flags[k] = [1.0 if f in codes else 0.0 for f in RULE_FEATURES]
    return norms, flags


def labels(rows: list[dict[str, Any]]) -> np.ndarray:
    return np.array([[1 if c in r["categories"] else 0 for c in CATEGORIES] for r in rows])


def platt(z: np.ndarray, y: np.ndarray) -> tuple[float, float]:
    if len(set(y.tolist())) < 2:
        return 1.0, 0.0
    lr = LogisticRegression(C=1e4, max_iter=1000, random_state=0).fit(z.reshape(-1, 1), y)
    return float(lr.coef_[0, 0]), float(lr.intercept_[0])


def tune_threshold(p: np.ndarray, y: np.ndarray) -> float:
    if y.sum() == 0:
        return 0.5
    for t in np.arange(0.95, MIN_THRESHOLD - 0.001, -0.01):
        if ((p >= t) & (y == 1)).sum() / y.sum() >= RECALL_TARGET:
            return round(float(t), 2)
    return MIN_THRESHOLD


def ece(p: np.ndarray, y: np.ndarray, bins: int = 10) -> float:
    edges = np.linspace(0, 1, bins + 1)
    total, err = len(p), 0.0
    for lo, hi in itertools.pairwise(edges):
        m = (p >= lo) & ((p < hi) if hi < 1 else (p <= hi))
        if m.any():
            err += m.sum() / total * abs(p[m].mean() - y[m].mean())
    return float(err)


def prf(pred: np.ndarray, y: np.ndarray) -> dict[str, float]:
    tp, fp, fn = (
        int((pred & (y == 1)).sum()),
        int((pred & (y == 0)).sum()),
        int((~pred & (y == 1)).sum()),
    )
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    return {
        "precision": round(p, 4),
        "recall": round(r, 4),
        "f1": round(2 * p * r / (p + r), 4) if p + r else 0.0,
        "support": int(y.sum()),
    }


def model_from_params(params: dict[str, Any]) -> Stage1Model:
    """Float (unquantized) model for evaluation; same inference code as production."""
    return Stage1Model(
        version=params["version"],
        classes=tuple(params["classes"]),
        index={g: i for i, g in enumerate(params["ngrams"])},
        idf=tuple(params["idf"]),
        weights=tuple(tuple(row) for row in params["coef"]),
        rule_features=tuple(params["rule_features"]),
        rule_weights=tuple(tuple(row) for row in params["rule_coef"]),
        intercept=tuple(params["intercept"]),
        platt_a=tuple(params["platt_a"]),
        platt_b=tuple(params["platt_b"]),
        thresholds=tuple(params["thresholds"]),
        manifest={},
    )


def train(
    rows: list[dict[str, Any]],
    *,
    max_features: int = 20000,
    c: float = 4.0,
    version: str | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    lexicon = load_lexicon(include_proposed=False)
    by = {s: [r for r in rows if r["split"] == s] for s in ("train", "val", "test")}
    if not by["train"] or not by["val"]:
        raise SystemExit("need train and val splits")
    feats = {s: featurize(by[s], lexicon) for s in by if by[s]}
    vec = TfidfVectorizer(
        analyzer=_analyzer,
        max_features=max_features,
        sublinear_tf=True,
        lowercase=False,
        norm="l2",
        smooth_idf=True,
        dtype=np.float64,
    )
    xt = vec.fit_transform(feats["train"][0])
    ngrams = [""] * len(vec.vocabulary_)
    for g, i in vec.vocabulary_.items():
        ngrams[i] = g

    def matrix(split: str) -> sparse.csr_matrix:
        norms, flags = feats[split]
        tf = xt if split == "train" else vec.transform(norms)
        return sparse.hstack([tf, sparse.csr_matrix(flags)]).tocsr()

    ys = {s: labels(by[s]) for s in by if by[s]}
    x_train, x_val = matrix("train"), matrix("val")
    n = len(ngrams)
    coef, rule_coef, intercept, pa, pb, thr = [], [], [], [], [], []
    for k, _cls in enumerate(CATEGORIES):
        lr = LogisticRegression(
            C=c,
            class_weight="balanced",
            solver="liblinear",
            max_iter=5000,
            random_state=0,
        )
        lr.fit(x_train, ys["train"][:, k])
        w = lr.coef_[0]
        coef.append(w[:n].tolist())
        rule_coef.append(w[n:].tolist())
        intercept.append(float(lr.intercept_[0]))
        a, b = platt(lr.decision_function(x_val), ys["val"][:, k])
        pa.append(a)
        pb.append(b)
        p_val = 1 / (1 + np.exp(-(a * lr.decision_function(x_val) + b)))
        thr.append(tune_threshold(p_val, ys["val"][:, k]))

    data_sha = hashlib.sha256(json.dumps([r["id"] for r in rows]).encode()).hexdigest()[:12]
    params: dict[str, Any] = {
        "version": version or datetime.now(UTC).strftime("s1-%Y%m%d-%H%M%S"),
        "classes": list(CATEGORIES),
        "analyzer": ANALYZER,
        "ngram_range": list(NGRAM_RANGE),
        "ngrams": ngrams,
        "idf": vec.idf_.tolist(),
        "coef": coef,
        "rule_features": list(RULE_FEATURES),
        "rule_coef": rule_coef,
        "intercept": intercept,
        "platt_a": pa,
        "platt_b": pb,
        "thresholds": thr,
        "normalization_version": NORMALIZATION_VERSION,
        "lexicon_version": lexicon.version,
        "dataset": {
            "sha": data_sha,
            "rows": len(rows),
            "draft": any(r.get("status") != "approved" for r in rows),
            "splits": {s: len(v) for s, v in by.items()},
        },
    }

    # Parity: the reference TF-IDF must equal sklearn's on real rows.
    model = model_from_params(params)
    sample = feats["val"][0][:25]
    ref = vec.transform(sample).toarray()
    for k, norm in enumerate(sample):
        mine = np.zeros(n)
        for i, v in model.tfidf(norm):
            mine[i] = v
        if not np.allclose(mine, ref[k], atol=1e-9):
            raise SystemExit("reference TF-IDF diverges from sklearn")

    metrics = evaluate(model, by["test"] or by["val"], lexicon, params)
    return params, metrics


def evaluate(
    model: Stage1Model, rows: list[dict[str, Any]], lexicon: Any, params: dict[str, Any]
) -> dict[str, Any]:
    y = labels(rows)
    probs, fused, lat = [], [], []
    for r in rows:
        t0 = time.perf_counter()
        nt = normalize(r["text"])
        lid = identify(nt)
        rr = apply_rules(nt, lid, lexicon)
        s1 = model.predict(nt.norm, frozenset(str(c) for c in rr.reason_codes))
        fused.append(fuse(rr, s1, lid, {}))
        lat.append((time.perf_counter() - t0) * 1000)
        probs.append([s1.probabilities[c] for c in CATEGORIES])
    p = np.array(probs)
    per_class = {}
    for k, cls in enumerate(CATEGORIES):
        pred = p[:, k] >= model.thresholds[k]
        per_class[cls] = {
            **prf(pred, y[:, k]),
            "threshold": model.thresholds[k],
            "ece": round(ece(p[:, k], y[:, k]), 4),
        }
    sev_true = [r["severity"] for r in rows]
    sev_pred = [f.severity.label for f in fused]
    crit_t = np.array([s == "critical" for s in sev_true])
    crit_p = np.array([s == "critical" for s in sev_pred])
    neg = np.array([not r["categories"] for r in rows])
    alarm = np.array([f.severity > Severity.NONE for f in fused])
    lat_sorted = sorted(lat)
    return {
        "rows": len(rows),
        "stage1_per_class": per_class,
        "stage1_macro_f1": round(statistics.mean(v["f1"] for v in per_class.values()), 4),
        "ece_mean": round(statistics.mean(v["ece"] for v in per_class.values()), 4),
        "pipeline": {
            "critical_recall": round(float((crit_t & crit_p).sum() / max(crit_t.sum(), 1)), 4),
            "critical_precision": round(float((crit_t & crit_p).sum() / max(crit_p.sum(), 1)), 4),
            "critical_support": int(crit_t.sum()),
            "hard_negative_false_alarm_rate": round(
                float((neg & alarm).sum() / max(neg.sum(), 1)), 4
            ),
            "hard_negative_support": int(neg.sum()),
            "abstain_rate": round(sum(f.abstain for f in fused) / len(fused), 4),
            "latency_ms_p50": round(lat_sorted[len(lat) // 2], 2),
            "latency_ms_p95": round(
                lat_sorted[min(len(lat) - 1, math.ceil(len(lat) * 0.95) - 1)], 2
            ),
        },
        "by_language_script": {
            f"{lang}/{script}": sum(
                1 for r in rows if (r["language"], r["script"]) == (lang, script)
            )
            for lang, script in {(r["language"], r["script"]) for r in rows}
        },
        "versions": {
            "stage1": params["version"],
            "lexicon": params["lexicon_version"],
            "normalization": params["normalization_version"],
            "dataset": params["dataset"]["sha"],
        },
        "draft_synthetic": params["dataset"]["draft"],
    }


GATES = {
    "critical_recall": (">=", 0.90),
    "critical_precision": (">=", 0.75),
    "hard_negative_false_alarm_rate": ("<=", 0.10),
}


def write_report(metrics: dict[str, Any], out_dir: Path, stem: str) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{stem}.json").write_text(json.dumps(metrics, indent=2), "utf-8")
    v, pipe = metrics["versions"], metrics["pipeline"]
    lines = [f"# Stage-1 metrics: {stem}", ""]
    if metrics["draft_synthetic"]:
        lines += [
            "> **DRAFT / SYNTHETIC BOOTSTRAP.** Trained and tested on unreviewed, template-"
            "generated English data. These numbers say the pipeline works end to end; they "
            "are **not** a measure of real-world performance and must not be quoted as such.",
            "",
        ]
    lines += [
        f"- Model `{v['stage1']}`, lexicon `{v['lexicon']}`, normalization `{v['normalization']}`, "
        f"dataset `{v['dataset']}`",
        f"- Test rows: {metrics['rows']} "
        f"({', '.join(f'{k}: {n}' for k, n in metrics['by_language_script'].items())}); "
        "am, am-Latn, om and ti have no data yet (native writers needed)",
        "",
        "## Stage 1 per class (test split)",
        "",
        "| class | precision | recall | F1 | ECE | threshold | support |",
        "|---|---|---|---|---|---|---|",
    ]
    for cls, m in metrics["stage1_per_class"].items():
        lines.append(
            f"| {cls} | {m['precision']} | {m['recall']} | {m['f1']} | {m['ece']} | "
            f"{m['threshold']} | {m['support']} |"
        )
    lines += [
        "",
        f"Macro F1 {metrics['stage1_macro_f1']}, mean ECE {metrics['ece_mean']}.",
        "",
        "## Pipeline (rules + Stage 1, fused)",
        "",
        "| metric | value | gate |",
        "|---|---|---|",
    ]
    for k, val in pipe.items():
        gate = GATES.get(k)
        status = ""
        if gate:
            ok = val >= gate[1] if gate[0] == ">=" else val <= gate[1]
            status = f"{gate[0]} {gate[1]} {'pass' if ok else 'FAIL'}"
        lines.append(f"| {k} | {val} | {status} |")
    path = out_dir / f"{stem}.md"
    path.write_text("\n".join(lines) + "\n", "utf-8")
    return path


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument(
        "--data", type=Path, default=Path("data/benchmark/drafts/synthetic-en-v1.jsonl")
    )
    ap.add_argument("--allow-drafts", action="store_true")
    ap.add_argument("--out", type=Path, default=Path("models/stage1/build/params.json"))
    ap.add_argument("--reports", type=Path, default=Path("reports/eval"))
    ap.add_argument("--max-features", type=int, default=20000)
    a = ap.parse_args()
    rows = load_rows(a.data, a.allow_drafts)
    params, metrics = train(rows, max_features=a.max_features)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(params), "utf-8")
    stem = f"stage1-{'bootstrap-' if metrics['draft_synthetic'] else ''}{params['version']}"
    report = write_report(metrics, a.reports, stem)
    print(f"params -> {a.out}\nreport -> {report}")
    print(json.dumps(metrics["pipeline"]))


if __name__ == "__main__":
    main()

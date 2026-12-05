from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from app.ai.eval.dataset import BenchmarkRow, load_benchmark
from app.ai.eval.metrics import Evaluation, ScoredRow, calculate_metrics
from app.ai.eval.report import baseline_snapshot, build_report, write_report


def _row(
    row_id: str,
    *,
    split: str,
    source: str = "synthetic",
    status: str = "draft",
    categories: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "id": row_id,
        "text": "Synthetic example only",
        "language": "en",
        "script": "latin",
        "categories": categories or [],
        "severity": "none",
        "is_quote_or_report": False,
        "source": source,
        "reviewers": [],
        "family_id": f"family-{row_id}",
        "split": split,
        "status": status,
        "kind": "harm" if categories else "negative",
    }


def _metrics(
    *,
    critical_precision: float,
    critical_recall: float,
    hard_negative_far: float,
    ece: float,
    category_precision: float,
) -> dict[str, Any]:
    cell = {
        "precision": category_precision,
        "recall": category_precision,
        "f1": category_precision,
        "false_alarm_rate": 1 - category_precision,
        "ece": ece,
        "support": 10,
        "examples": 20,
    }
    return {
        "summary": {
            "critical_precision": critical_precision,
            "critical_recall": critical_recall,
            "hard_negative_false_alarm_rate": hard_negative_far,
            "ece": ece,
            "abstain_rate": 0.1,
            "latency_ms_p50": 5.0,
            "latency_ms_p95": 10.0,
            "cost_usd_per_1000_checks": 0.0,
            "overall": {
                "precision": category_precision,
                "recall": category_precision,
                "f1": category_precision,
                "support": 10,
            },
        },
        "per_category": {
            "sextortion|en|latin": {
                "category": "sextortion",
                "language": "en",
                "script": "latin",
                "rules": cell,
                "stage1": cell,
                "fusion": cell,
            }
        },
        "per_language": {"en": {"precision": category_precision, "recall": category_precision}},
        "language_recall_gap": None,
    }


def _build(
    tmp_path: Path,
    *,
    metrics: dict[str, Any],
    baseline: dict[str, Any] | None = None,
    registration_requested: bool = False,
    persisted: bool = False,
) -> dict[str, Any]:
    dataset_path = tmp_path / "benchmark.jsonl"
    dataset_path.write_text(json.dumps(_row("test-1", split="test")) + "\n", encoding="utf-8")
    benchmark = load_benchmark(dataset_path, allow_drafts=True)
    return build_report(
        benchmark=benchmark,
        metrics=metrics,
        versions={
            "model": "stage1-test",
            "lexicon": "lexicon-test",
            "template": "template-test",
            "prompt": "prompt-test",
            "dataset": "sha256:test",
        },
        model_registry_record={
            "name": "stage1",
            "version": "stage1-test",
            "sha256": "abc",
            "signature": "test-signature",
            "active": False,
            "registration_requested": registration_requested,
            "persisted": persisted,
        },
        stage2_mode="off",
        report_date=date(2025, 1, 2),
        baseline=baseline,
    )


def test_loader_selects_test_split_and_requires_explicit_draft_permission(tmp_path: Path) -> None:
    path = tmp_path / "benchmark.jsonl"
    path.write_text(
        "\n".join(
            json.dumps(_row(row_id, split=split))
            for row_id, split in (("train-1", "train"), ("test-1", "test"))
        )
        + "\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="--allow-drafts"):
        load_benchmark(path)

    benchmark = load_benchmark(path, allow_drafts=True)
    assert len(benchmark.rows) == 2
    assert [row.id for row in benchmark.test_rows] == ["test-1"]
    assert benchmark.native_reviewed is False


def test_loader_rejects_non_synthetic_rows(tmp_path: Path) -> None:
    path = tmp_path / "benchmark.jsonl"
    path.write_text(
        json.dumps(_row("not-synthetic", split="test", source="user-submitted")) + "\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="not labelled synthetic"):
        load_benchmark(path, allow_drafts=True)


def test_category_false_alarm_rate_uses_hard_negatives() -> None:
    positive = BenchmarkRow.model_validate(_row("harm", split="test", categories=["sextortion"]))
    hard_negative = BenchmarkRow.model_validate({**_row("banter", split="test"), "kind": "banter"})
    easy_negative = BenchmarkRow.model_validate(_row("negative", split="test"))
    scored = Evaluation(
        rows=(
            ScoredRow(
                positive,
                {},
                {"sextortion": 0.9},
                frozenset({"sextortion"}),
                {"sextortion": 0.9},
                "high",
                False,
                1,
            ),
            ScoredRow(hard_negative, {}, {}, frozenset(), {"sextortion": 0.9}, "none", False, 1),
            ScoredRow(easy_negative, {}, {}, frozenset(), {"sextortion": 0.0}, "none", False, 1),
        ),
        stage2_attempts=0,
        stage2_successes=0,
        stage2_errors={},
        estimated_input_tokens=0,
        estimated_output_tokens=0,
        estimated_cost_usd=0.0,
        input_rate_per_million=0.0,
        output_rate_per_million=0.0,
    )

    metrics = calculate_metrics(scored)
    fusion = metrics["per_category"]["sextortion|en|latin"]["fusion"]
    assert fusion["false_alarm_rate"] == 0.5


def test_degraded_fixture_fails_quality_and_baseline_gates(tmp_path: Path) -> None:
    baseline_metrics = _metrics(
        critical_precision=0.9,
        critical_recall=0.95,
        hard_negative_far=0.02,
        ece=0.05,
        category_precision=0.9,
    )
    good_report = _build(tmp_path, metrics=baseline_metrics)
    baseline = baseline_snapshot(good_report["dataset"]["evaluation_sha256"], baseline_metrics)

    degraded = _metrics(
        critical_precision=0.6,
        critical_recall=0.5,
        hard_negative_far=0.2,
        ece=0.3,
        category_precision=0.5,
    )
    report = _build(tmp_path, metrics=degraded, baseline=baseline)
    assert report["passed"] is False
    failures = {gate["name"] for gate in report["gates"] if not gate["passed"]}
    assert "critical_recall" in failures
    assert "critical_precision" in failures
    assert "hard_negative_false_alarm_rate" in failures
    assert "baseline:per_category.sextortion|en|latin.fusion.f1" in failures


def test_report_files_disclose_synthetic_and_native_review_status(tmp_path: Path) -> None:
    metrics = _metrics(
        critical_precision=0.8,
        critical_recall=0.95,
        hard_negative_far=0.05,
        ece=0.1,
        category_precision=0.8,
    )
    report = _build(tmp_path, metrics=metrics)
    markdown_path, json_path = write_report(tmp_path / "reports", report)
    markdown = markdown_path.read_text(encoding="utf-8")
    payload = json.loads(json_path.read_text(encoding="utf-8"))

    assert "Synthetic data only" in markdown
    assert "Native review is not complete" in markdown
    assert payload["dataset"]["source"] == "synthetic"
    assert payload["dataset"]["native_reviewed"] is False
    assert payload["versions"]["prompt"] == "prompt-test"


def test_requested_registry_write_is_a_gate(tmp_path: Path) -> None:
    metrics = _metrics(
        critical_precision=0.8,
        critical_recall=0.95,
        hard_negative_far=0.05,
        ece=0.1,
        category_precision=0.8,
    )
    report = _build(tmp_path, metrics=metrics, registration_requested=True)
    assert report["passed"] is False
    gate = next(g for g in report["gates"] if g["name"] == "model_registry_persisted")
    assert gate["passed"] is False

    persisted = _build(tmp_path, metrics=metrics, registration_requested=True, persisted=True)
    assert next(g for g in persisted["gates"] if g["name"] == "model_registry_persisted")["passed"]

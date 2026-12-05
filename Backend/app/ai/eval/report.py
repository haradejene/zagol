"""CI gates, baseline comparison, and privacy-safe Markdown/JSON reports."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

from app.ai.eval.dataset import Benchmark

BASELINE_SCHEMA_VERSION = 1
REGRESSION_TOLERANCE = 0.02


def _gate(
    name: str,
    observed: float | None,
    *,
    operator: str,
    threshold: float,
    level: str = "error",
) -> dict[str, Any]:
    if observed is None:
        passed = False
    elif operator == ">=":
        passed = observed >= threshold
    else:
        passed = observed <= threshold
    return {
        "name": name,
        "observed": observed,
        "operator": operator,
        "threshold": threshold,
        "level": level,
        "passed": passed,
    }


def baseline_snapshot(
    evaluation_sha256: str,
    metrics: dict[str, Any],
    *,
    native_reviewed: bool = False,
) -> dict[str, Any]:
    summary = metrics["summary"]
    baseline_metrics: dict[str, Any] = {
        key: summary[key]
        for key in (
            "critical_precision",
            "critical_recall",
            "hard_negative_false_alarm_rate",
            "ece",
            "overall",
        )
    }
    baseline_metrics["per_category"] = {
        key: {
            classifier: {
                metric: value
                for metric, value in cell[classifier].items()
                if metric in {"precision", "recall", "f1", "false_alarm_rate", "ece"}
            }
            for classifier in ("rules", "stage1", "fusion")
        }
        for key, cell in metrics["per_category"].items()
    }
    return {
        "schema_version": BASELINE_SCHEMA_VERSION,
        "source": "synthetic",
        "native_reviewed": native_reviewed,
        "evaluation_sha256": evaluation_sha256,
        "metrics": baseline_metrics,
    }


def _compare_baseline(
    current: dict[str, Any], baseline: dict[str, Any]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    comparisons: list[dict[str, Any]] = []
    gates: list[dict[str, Any]] = []
    higher_is_better = {
        "critical_precision",
        "critical_recall",
        "precision",
        "recall",
        "f1",
    }
    lower_is_better = {
        "hard_negative_false_alarm_rate",
        "ece",
        "false_alarm_rate",
    }

    def compare(name: str, current_value: Any, baseline_value: Any) -> None:
        if not isinstance(current_value, (int, float)) or not isinstance(
            baseline_value, (int, float)
        ):
            return
        metric = name.rsplit(".", 1)[-1]
        if metric in higher_is_better:
            regression = baseline_value - current_value
        elif metric in lower_is_better:
            regression = current_value - baseline_value
        else:
            return
        passed = regression <= REGRESSION_TOLERANCE
        comparisons.append(
            {
                "metric": name,
                "current": current_value,
                "baseline": baseline_value,
                "regression": regression,
                "tolerance": REGRESSION_TOLERANCE,
                "passed": passed,
            }
        )
        if not passed:
            gates.append(
                {
                    "name": f"baseline:{name}",
                    "observed": regression,
                    "operator": "<=",
                    "threshold": REGRESSION_TOLERANCE,
                    "level": "error",
                    "passed": False,
                }
            )

    for metric in (
        "critical_precision",
        "critical_recall",
        "hard_negative_false_alarm_rate",
        "ece",
    ):
        compare(metric, current["summary"].get(metric), baseline["metrics"].get(metric))
    for metric in ("precision", "recall", "f1"):
        compare(
            f"overall.{metric}",
            current["summary"]["overall"].get(metric),
            baseline["metrics"].get("overall", {}).get(metric),
        )
    current_cells = current["per_category"]
    baseline_cells = baseline["metrics"].get("per_category", {})
    for key in sorted(set(current_cells) & set(baseline_cells)):
        for classifier in ("rules", "stage1", "fusion"):
            for metric in ("precision", "recall", "f1", "false_alarm_rate", "ece"):
                compare(
                    f"per_category.{key}.{classifier}.{metric}",
                    current_cells[key][classifier].get(metric),
                    baseline_cells[key].get(classifier, {}).get(metric),
                )
    return comparisons, gates


def build_report(
    *,
    benchmark: Benchmark,
    metrics: dict[str, Any],
    versions: dict[str, str],
    model_registry_record: dict[str, Any],
    stage2_mode: str,
    report_date: date,
    baseline: dict[str, Any] | None,
) -> dict[str, Any]:
    summary = metrics["summary"]
    gates = [
        _gate("critical_recall", summary["critical_recall"], operator=">=", threshold=0.90),
        _gate("critical_precision", summary["critical_precision"], operator=">=", threshold=0.75),
        _gate(
            "hard_negative_false_alarm_rate",
            summary["hard_negative_false_alarm_rate"],
            operator="<=",
            threshold=0.10,
        ),
    ]

    recall_gap = metrics["language_recall_gap"]
    if recall_gap is None:
        gates.append(
            {
                "name": "language_recall_gap",
                "observed": None,
                "operator": "<=",
                "threshold": 0.15,
                "level": "warning",
                "passed": False,
                "note": "Not computable with fewer than two languages.",
            }
        )
    else:
        gates.append(
            _gate(
                "language_recall_gap",
                recall_gap,
                operator="<=",
                threshold=0.15,
                level="warning",
            )
        )

    registry = model_registry_record
    if registry.get("registration_requested"):
        gates.append(
            {
                "name": "model_registry_persisted",
                "observed": registry.get("persisted", False),
                "operator": "==",
                "threshold": True,
                "level": "error",
                "passed": registry.get("persisted", False) is True,
                "note": registry.get("persistence_error"),
            }
        )

    comparison: dict[str, Any] = {"status": "not_configured", "metrics": []}
    if baseline is not None:
        if baseline.get("schema_version") != BASELINE_SCHEMA_VERSION:
            raise ValueError("baseline has an unsupported schema version")
        if baseline.get("source") != "synthetic":
            raise ValueError("baseline must be labelled synthetic")
        if baseline.get("evaluation_sha256") != benchmark.evaluation_sha256:
            comparison = {
                "status": "test_split_changed",
                "metrics": [],
                "note": (
                    "The frozen evaluation split changed; review and "
                    "explicitly update the baseline."
                ),
            }
            gates.append(
                {
                    "name": "baseline_test_split_unchanged",
                    "observed": False,
                    "operator": "==",
                    "threshold": True,
                    "level": "error",
                    "passed": False,
                }
            )
        else:
            comparisons, baseline_gates = _compare_baseline(metrics, baseline)
            comparison = {"status": "compared", "metrics": comparisons}
            gates.extend(baseline_gates)

    failed = [gate for gate in gates if gate["level"] == "error" and not gate["passed"]]
    return {
        "schema_version": 1,
        "date": report_date.isoformat(),
        "dataset": {
            "path": benchmark.path.name,
            "source": "synthetic",
            "sha256": benchmark.sha256,
            "evaluation_sha256": benchmark.evaluation_sha256,
            "rows_total": len(benchmark.rows),
            "test_rows": len(benchmark.test_rows),
            "native_reviewed_rows": benchmark.native_reviewed_rows,
            "native_reviewed": benchmark.native_reviewed,
        },
        "versions": versions,
        "model_registry_record": model_registry_record,
        "stage2": {"mode": stage2_mode},
        "metrics": metrics,
        "baseline_comparison": comparison,
        "gates": gates,
        "passed": not failed,
    }


def write_baseline(path: Path, report: dict[str, Any]) -> None:
    if not report["passed"]:
        raise ValueError("refusing to write a baseline from a report that failed its gates")
    payload = baseline_snapshot(
        report["dataset"]["evaluation_sha256"],
        report["metrics"],
        native_reviewed=report["dataset"]["native_reviewed"],
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def write_report(directory: Path, report: dict[str, Any]) -> tuple[Path, Path]:
    directory.mkdir(parents=True, exist_ok=True)
    stem = report["date"]
    json_path = directory / f"{stem}.json"
    markdown_path = directory / f"{stem}.md"
    json_path.write_text(
        json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    markdown_path.write_text(render_markdown(report), encoding="utf-8")
    return markdown_path, json_path


def _show(value: Any) -> str:
    if value is None:
        return "N/A"
    if isinstance(value, float):
        return f"{value:.4f}"
    return str(value)


def render_markdown(report: dict[str, Any]) -> str:
    dataset = report["dataset"]
    summary = report["metrics"]["summary"]
    reviewed = dataset["native_reviewed_rows"]
    total = dataset["rows_total"]
    review_text = (
        f"Native reviewer approvals recorded for {reviewed}/{total} rows."
        if dataset["native_reviewed"]
        else f"Native review is not complete ({reviewed}/{total} rows have recorded approvals)."
    )
    lines = [
        f"# AI evaluation - {report['date']}",
        "",
        "> **Synthetic data only.** Every evaluated row is labelled `source: synthetic`; "
        "results are not evidence of real-world performance.",
        f"> {review_text}",
        "",
        "## Versions",
        "",
        "| Component | Version |",
        "|---|---|",
    ]
    for name in ("model", "lexicon", "template", "prompt", "dataset"):
        lines.append(f"| {name} | `{report['versions'].get(name, 'unknown')}` |")
    lines.extend(
        [
            "",
            f"Stage 2: `{report['stage2']['mode']}`. "
            f"Dataset rows: {dataset['rows_total']} total, {dataset['test_rows']} evaluated.",
            (
                "Model registry: "
                + (
                    "candidate persisted."
                    if report["model_registry_record"].get("persisted")
                    else (
                        "persistence requested but failed."
                        if report["model_registry_record"].get("registration_requested")
                        else "candidate not persisted (offline/local mode)."
                    )
                )
            ),
            "",
            "## Aggregate metrics",
            "",
            "| Metric | Value |",
            "|---|---:|",
            f"| Critical precision | {_show(summary['critical_precision'])} |",
            f"| Critical recall | {_show(summary['critical_recall'])} |",
            "| Hard-negative false-alarm rate | "
            f"{_show(summary['hard_negative_false_alarm_rate'])} |",
            f"| ECE (macro, fusion) | {_show(summary['ece'])} |",
            "| Best-to-worst language recall gap | "
            f"{_show(report['metrics']['language_recall_gap'])} |",
            f"| Abstain rate | {_show(summary['abstain_rate'])} |",
            "| Latency p50 / p95 (ms) | "
            f"{_show(summary['latency_ms_p50'])} / {_show(summary['latency_ms_p95'])} |",
            "| Estimated cost / 1,000 checks (USD) | "
            f"{_show(summary['cost_usd_per_1000_checks'])} |",
            "",
            (
                "The cost estimate uses recorded token estimates and the rates shown in the JSON "
                "report; it is not a provider invoice."
            ),
            "",
            "## CI gates",
            "",
            "| Gate | Result | Threshold | Status |",
            "|---|---:|---:|---|",
        ]
    )
    for gate in report["gates"]:
        result = _show(gate["observed"])
        status = "PASS" if gate["passed"] else ("WARN" if gate["level"] == "warning" else "FAIL")
        lines.append(
            f"| {gate['name']} | {result} | {gate['operator']} {gate['threshold']} | {status} |"
        )
    lines.extend(
        [
            "",
            f"Overall gate result: **{'PASS' if report['passed'] else 'FAIL'}**.",
            "",
            "## Per-category x language x script",
            "",
            "| Category | Language | Script | Classifier | Precision | Recall | F1 | "
            "FAR (hard neg.) | ECE | N |",
            "|---|---|---|---|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for cell in report["metrics"]["per_category"].values():
        for classifier in ("rules", "stage1", "fusion"):
            metric = cell[classifier]
            lines.append(
                f"| {cell['category']} | {cell['language']} | {cell['script']} | {classifier} "
                f"| {_show(metric['precision'])} | {_show(metric['recall'])} "
                f"| {_show(metric['f1'])} | {_show(metric['false_alarm_rate'])} "
                f"| {_show(metric['ece'])} | {metric['examples']} |"
            )
    lines.extend(["", "## Baseline comparison", ""])
    comparison = report["baseline_comparison"]
    if comparison["status"] == "compared":
        lines.extend(
            [
                "| Metric | Current | Baseline | Regression | Status |",
                "|---|---:|---:|---:|---|",
            ]
        )
        for item in comparison["metrics"]:
            lines.append(
                f"| {item['metric']} | {_show(item['current'])} | {_show(item['baseline'])} "
                f"| {_show(item['regression'])} | {'PASS' if item['passed'] else 'FAIL'} |"
            )
    else:
        lines.append(f"Baseline status: `{comparison['status']}`.")
        if "note" in comparison:
            lines.append(comparison["note"])
    lines.append("")
    return "\n".join(lines)

"""Pipeline execution and benchmark metrics."""

from __future__ import annotations

import json
import math
import time
from collections import defaultdict
from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING

from app.ai.fusion import fuse
from app.ai.langid import identify
from app.ai.lexicon import Lexicon
from app.ai.llm import LLMError, LLMGateway
from app.ai.normalize import NORMALIZATION_VERSION, normalize
from app.ai.reasons import CATEGORIES
from app.ai.redaction import redact
from app.ai.rules import apply_rules
from app.ai.stage1 import Stage1Model
from app.ai.stage2 import load_detect_prompt, run_stage2

if TYPE_CHECKING:
    from app.ai.eval.dataset import Benchmark, BenchmarkRow

CATEGORY_THRESHOLD = 0.5
ECE_BINS = 10


@dataclass(frozen=True, slots=True)
class ScoredRow:
    row: BenchmarkRow
    rules: dict[str, float]
    stage1: dict[str, float]
    stage1_flagged: frozenset[str]
    fusion: dict[str, float]
    severity: str
    abstain: bool
    latency_ms: float


@dataclass(frozen=True, slots=True)
class Evaluation:
    rows: tuple[ScoredRow, ...]
    stage2_attempts: int
    stage2_successes: int
    stage2_errors: dict[str, int]
    estimated_input_tokens: int
    estimated_output_tokens: int
    estimated_cost_usd: float
    input_rate_per_million: float
    output_rate_per_million: float


def _ece(probabilities: list[float], labels: list[bool]) -> float:
    if not probabilities:
        return 0.0
    total = len(probabilities)
    error = 0.0
    for bin_index in range(ECE_BINS):
        indexes = [
            i
            for i, probability in enumerate(probabilities)
            if min(int(probability * ECE_BINS), ECE_BINS - 1) == bin_index
        ]
        if not indexes:
            continue
        confidence = sum(probabilities[i] for i in indexes) / len(indexes)
        accuracy = sum(labels[i] for i in indexes) / len(indexes)
        error += len(indexes) / total * abs(accuracy - confidence)
    return error


def _prf(labels: list[bool], predictions: list[bool]) -> dict[str, float | int | None]:
    tp = sum(actual and predicted for actual, predicted in zip(labels, predictions, strict=True))
    fp = sum(
        not actual and predicted for actual, predicted in zip(labels, predictions, strict=True)
    )
    fn = sum(
        actual and not predicted for actual, predicted in zip(labels, predictions, strict=True)
    )
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else None
    f1 = (
        2 * precision * recall / (precision + recall)
        if recall is not None and precision + recall
        else (0.0 if recall is not None else None)
    )
    return {"precision": precision, "recall": recall, "f1": f1, "support": sum(labels)}


def _is_hard_negative(row: ScoredRow) -> bool:
    return row.row.kind not in (None, "harm") or not row.row.categories


def _classifier_metrics(
    rows: list[ScoredRow], *, category: str, source: str
) -> dict[str, float | int | None]:
    labels = [category in row.row.categories for row in rows]
    if source == "stage1":
        probabilities = [row.stage1.get(category, 0.0) for row in rows]
        predictions = [category in row.stage1_flagged for row in rows]
    elif source == "rules":
        probabilities = [row.rules.get(category, 0.0) for row in rows]
        predictions = [probability >= CATEGORY_THRESHOLD for probability in probabilities]
    else:
        probabilities = [row.fusion.get(category, 0.0) for row in rows]
        predictions = [probability >= CATEGORY_THRESHOLD for probability in probabilities]
    stats = _prf(labels, predictions)
    hard_negatives = [
        (row, predicted)
        for row, predicted in zip(rows, predictions, strict=True)
        if _is_hard_negative(row)
    ]
    false_alarms = sum(predicted for _, predicted in hard_negatives)
    stats["false_alarm_rate"] = false_alarms / len(hard_negatives) if hard_negatives else None
    stats["ece"] = _ece(probabilities, labels)
    stats["examples"] = len(labels)
    return stats


async def evaluate_pipeline(
    benchmark: Benchmark,
    model: Stage1Model,
    lexicon: Lexicon,
    *,
    gateway: LLMGateway | None,
    input_rate_per_million: float,
    output_rate_per_million: float,
) -> Evaluation:
    """Run rules, Stage 1 and fusion; Stage 2 is called only when a gateway was requested."""
    scored: list[ScoredRow] = []
    stage2_attempts = 0
    stage2_successes = 0
    stage2_errors: dict[str, int] = defaultdict(int)
    input_tokens = 0
    output_tokens = 0
    system_prompt, _ = load_detect_prompt()

    for row in benchmark.test_rows:
        started = time.perf_counter()
        normalized = normalize(row.text)
        langid = identify(normalized)
        rules = apply_rules(normalized, langid, lexicon)
        rule_codes = frozenset(str(code) for code in rules.reason_codes)
        stage1 = model.predict(normalized.norm, rule_codes)

        stage2 = None
        if gateway is not None:
            stage2_attempts += 1
            redacted = redact(row.text)
            input_tokens += math.ceil((len(system_prompt) + len(redacted.redacted)) / 4)
            try:
                stage2 = await run_stage2(gateway, redacted)
            except LLMError as exc:
                stage2_errors[exc.error_code] += 1
            else:
                stage2_successes += 1
                output_tokens += math.ceil(len(json.dumps(asdict(stage2), default=str)) / 4)

        versions = {
            "normalization": NORMALIZATION_VERSION,
            "lexicon": lexicon.version,
            "stage1": model.version,
        }
        if stage2 is not None:
            versions["stage2"] = f"{stage2.model}:{stage2.prompt_version}"
        result = fuse(rules, stage1, langid, versions, s2=stage2)
        scored.append(
            ScoredRow(
                row=row,
                rules=rules.categories,
                stage1=stage1.probabilities,
                stage1_flagged=frozenset(stage1.flagged),
                fusion=result.categories,
                severity=result.severity.label,
                abstain=result.abstain,
                latency_ms=(time.perf_counter() - started) * 1000,
            )
        )

    cost = (
        input_tokens * input_rate_per_million + output_tokens * output_rate_per_million
    ) / 1_000_000
    return Evaluation(
        rows=tuple(scored),
        stage2_attempts=stage2_attempts,
        stage2_successes=stage2_successes,
        stage2_errors=dict(stage2_errors),
        estimated_input_tokens=input_tokens,
        estimated_output_tokens=output_tokens,
        estimated_cost_usd=cost,
        input_rate_per_million=input_rate_per_million,
        output_rate_per_million=output_rate_per_million,
    )


def calculate_metrics(evaluation: Evaluation) -> dict[str, object]:
    rows = list(evaluation.rows)
    per_category: dict[str, dict[str, object]] = {}
    ece_values: list[float] = []
    category_groups: dict[tuple[str, str], list[ScoredRow]] = defaultdict(list)
    for row in rows:
        category_groups[(row.row.language, row.row.script)].append(row)

    for (language, script), group in sorted(category_groups.items()):
        for category in CATEGORIES:
            key = f"{category}|{language}|{script}"
            rules_metrics = _classifier_metrics(group, category=category, source="rules")
            stage1_metrics = _classifier_metrics(group, category=category, source="stage1")
            fusion_metrics = _classifier_metrics(group, category=category, source="fusion")
            per_category[key] = {
                "category": category,
                "language": language,
                "script": script,
                "rules": rules_metrics,
                "stage1": stage1_metrics,
                "fusion": fusion_metrics,
            }
            ece = fusion_metrics["ece"]
            if isinstance(ece, (int, float)):
                ece_values.append(float(ece))

    critical_labels = [row.row.severity == "critical" for row in rows]
    critical_predictions = [row.severity == "critical" for row in rows]
    critical = _prf(critical_labels, critical_predictions)

    hard_negatives = [row for row in rows if _is_hard_negative(row)]
    hard_negative_falses = sum(
        row.severity != "none" or any(p >= CATEGORY_THRESHOLD for p in row.fusion.values())
        for row in hard_negatives
    )
    hard_negative_far = hard_negative_falses / len(hard_negatives) if hard_negatives else None

    overall_labels = [bool(row.row.categories) for row in rows]
    overall_predictions = [
        row.severity != "none" or any(p >= CATEGORY_THRESHOLD for p in row.fusion.values())
        for row in rows
    ]
    overall = _prf(overall_labels, overall_predictions)
    language_metrics: dict[str, dict[str, float | int | None]] = {}
    for language in sorted({row.row.language for row in rows}):
        language_rows = [row for row in rows if row.row.language == language]
        labels = [bool(row.row.categories) for row in language_rows]
        predictions = [
            row.severity != "none" or any(p >= CATEGORY_THRESHOLD for p in row.fusion.values())
            for row in language_rows
        ]
        language_metrics[language] = _prf(labels, predictions)

    recalls = [m["recall"] for m in language_metrics.values() if m["recall"] is not None]
    recall_gap = max(recalls) - min(recalls) if len(recalls) > 1 else None
    latencies = sorted(row.latency_ms for row in rows)

    return {
        "summary": {
            "examples": len(rows),
            "overall": overall,
            "critical_precision": critical["precision"],
            "critical_recall": critical["recall"],
            "hard_negative_false_alarm_rate": hard_negative_far,
            "ece": sum(ece_values) / len(ece_values) if ece_values else 0.0,
            "abstain_rate": sum(row.abstain for row in rows) / len(rows) if rows else 0.0,
            "latency_ms_p50": _percentile(latencies, 0.50),
            "latency_ms_p95": _percentile(latencies, 0.95),
            "cost_usd_per_1000_checks": evaluation.estimated_cost_usd / len(rows) * 1000
            if rows
            else 0.0,
            "stage2_attempts": evaluation.stage2_attempts,
            "stage2_successes": evaluation.stage2_successes,
            "stage2_errors": evaluation.stage2_errors,
            "estimated_input_tokens": evaluation.estimated_input_tokens,
            "estimated_output_tokens": evaluation.estimated_output_tokens,
            "cost_estimate_rates_usd_per_million": {
                "input": evaluation.input_rate_per_million,
                "output": evaluation.output_rate_per_million,
            },
        },
        "per_category": per_category,
        "per_language": language_metrics,
        "language_recall_gap": recall_gap,
    }


def _percentile(values: list[float], percentile: float) -> float:
    if not values:
        return 0.0
    if len(values) == 1:
        return values[0]
    rank = max(0, math.ceil(percentile * len(values)) - 1)
    return values[rank]

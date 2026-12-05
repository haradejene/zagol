"""Synthetic-only benchmark loading and review-status accounting."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.ai.reasons import CATEGORIES

SeverityLabel = Literal["none", "low", "medium", "high", "critical"]
Split = Literal["train", "val", "test"]


class BenchmarkRow(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True, strict=True)

    id: str = Field(min_length=1)
    text: str = Field(min_length=1)
    language: str = Field(min_length=1)
    script: str = Field(min_length=1)
    categories: list[str]
    severity: SeverityLabel
    is_quote_or_report: bool
    source: Literal["synthetic"]
    reviewers: list[str] = Field(default_factory=list)
    family_id: str = Field(min_length=1)
    split: Split
    status: Literal["draft", "approved"]
    kind: str | None = None


@dataclass(frozen=True, slots=True)
class Benchmark:
    path: Path
    sha256: str
    evaluation_sha256: str
    rows: tuple[BenchmarkRow, ...]
    test_rows: tuple[BenchmarkRow, ...]
    native_reviewed_rows: int

    @property
    def native_reviewed(self) -> bool:
        return bool(self.rows) and self.native_reviewed_rows == len(self.rows)


def _reviewed(row: BenchmarkRow) -> bool:
    reviewers = {name.strip() for name in row.reviewers if name.strip()}
    return row.status == "approved" and len(reviewers) >= 2


def load_benchmark(
    path: Path, *, allow_drafts: bool = False, limit: int | None = None
) -> Benchmark:
    """Load synthetic JSONL, reject non-synthetic rows, and select only the frozen test split."""
    raw = path.read_bytes()
    parsed: list[BenchmarkRow] = []
    for line_number, line in enumerate(raw.decode("utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            data = json.loads(line)
        except json.JSONDecodeError:
            raise ValueError(f"benchmark JSONL has invalid JSON at line {line_number}") from None
        if not isinstance(data, dict) or data.get("source") != "synthetic":
            raise ValueError(f"benchmark row {line_number} is not labelled synthetic")
        try:
            row = BenchmarkRow.model_validate(data)
        except ValidationError:
            raise ValueError(f"benchmark row {line_number} has an invalid schema") from None
        unknown = set(row.categories) - set(CATEGORIES)
        if unknown:
            raise ValueError(f"benchmark row {line_number} has an unknown category")
        if row.status != "approved" and not allow_drafts:
            raise ValueError("draft benchmark rows require --allow-drafts")
        parsed.append(row)

    test_rows = [row for row in parsed if row.split == "test"]
    if limit is not None:
        if limit < 1:
            raise ValueError("--limit must be positive")
        test_rows = test_rows[:limit]
    if not parsed or not test_rows:
        raise ValueError("benchmark must contain at least one test-split row")

    test_digest = hashlib.sha256()
    for row in test_rows:
        test_digest.update(row.id.encode("utf-8"))
        test_digest.update(b"\0")
        test_digest.update(hashlib.sha256(row.text.encode("utf-8")).digest())
        test_digest.update(b"\0")
        test_digest.update(
            json.dumps(
                {
                    "categories": sorted(row.categories),
                    "severity": row.severity,
                    "language": row.language,
                    "script": row.script,
                    "kind": row.kind,
                    "is_quote_or_report": row.is_quote_or_report,
                },
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        )
        test_digest.update(b"\n")

    return Benchmark(
        path=path,
        sha256=hashlib.sha256(raw).hexdigest(),
        evaluation_sha256=test_digest.hexdigest(),
        rows=tuple(parsed),
        test_rows=tuple(test_rows),
        native_reviewed_rows=sum(_reviewed(row) for row in parsed),
    )

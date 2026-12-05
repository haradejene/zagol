"""S8: synthetic generator: synthetic-only drafts, family splits, no local text invented."""

from __future__ import annotations

import csv
import json
import math
from pathlib import Path

from scripts.generate_synthetic import cohen_kappa, generate, merge_review, write_outputs


def test_rows_are_synthetic_drafts_split_by_family(tmp_path: Path) -> None:
    rows, briefs = generate(seed=5, samples=1)
    assert rows
    assert {r.source for r in rows} == {"synthetic"}
    assert {r.status for r in rows} == {"draft"}
    assert {r.language for r in rows} == {"en"}  # offline provider writes English only
    fam_split: dict[str, set[str]] = {}
    for r in rows:
        fam_split.setdefault(r.family_id, set()).add(r.split)
    assert all(len(s) == 1 for s in fam_split.values())  # no family straddles splits
    assert {r.split for r in rows} == {"train", "val", "test"}
    cats = {c for r in rows for c in r.categories}
    assert cats == {
        "sextortion",
        "threat",
        "harassment",
        "doxxing_threat",
        "stalking",
        "impersonation",
    }
    assert any(not r.categories for r in rows)  # hard negatives present
    assert any(r.severity == "critical" for r in rows)

    assert {b["language"] for b in briefs} == {"am", "am-Latn", "om", "ti"}
    assert all(b["draft_text"] == "" and b["status"] == "needs_native_writer" for b in briefs)

    data, review = write_outputs(rows, briefs, "x", tmp_path / "d", tmp_path / "r")
    assert len(data.read_text("utf-8").splitlines()) == len(rows)
    with review.open(encoding="utf-8-sig", newline="") as fh:
        assert len(list(csv.DictReader(fh))) == len(rows) + len(briefs)


def test_generation_is_deterministic() -> None:
    a, _ = generate(seed=9, samples=1)
    b, _ = generate(seed=9, samples=1)
    assert [r.text for r in a] == [r.text for r in b]


def test_quote_lowers_severity_and_adds_code() -> None:
    rows, _ = generate(seed=5, samples=1)
    quoted = [r for r in rows if r.is_quote_or_report]
    assert quoted
    assert all("BENIGN_QUOTE" in r.reason_codes for r in quoted)
    assert all(r.severity != "critical" for r in quoted)


def test_kappa_and_merge(tmp_path: Path) -> None:
    assert cohen_kappa(["a", "b", "a", "b"], ["a", "b", "a", "b"]) == 1.0
    assert math.isnan(cohen_kappa([], []))
    rows, briefs = generate(seed=5, samples=1)
    _, review = write_outputs(rows[:3], briefs[:1], "m", tmp_path / "d", tmp_path / "r")
    with review.open(encoding="utf-8-sig", newline="") as fh:
        sheet = list(csv.DictReader(fh))
    for i, r in enumerate(sheet):
        r.update(
            reviewer_1="rev-a",
            reviewer_2="rev-b",
            label_1="approve",
            label_2="approve" if i else "reject",
            final_status="approved" if i < 2 else "rejected",
        )
    with review.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(sheet[0]))
        w.writeheader()
        w.writerows(sheet)
    out = tmp_path / "benchmark.jsonl"
    stats = merge_review(review, out)
    assert stats["approved"] == 2
    lines = [json.loads(x) for x in out.read_text("utf-8").splitlines()]
    assert all(x["status"] == "approved" and x["source"] == "synthetic" for x in lines)

"""Export lexicon entries to CSV for native-speaker review (AI_SPEC section 4).

Columns: id, language, pattern, gloss_en, reason_code, status (+ kind, weight,
needs_native_review, reviewer). Reviewers fill gloss/status/reviewer; a maintainer copies approved
rows back into the YAML. One CSV per language file, written to reports/lexicon_review/.

Usage: python -m scripts.export_lexicon_review [--all] [--out DIR]
(local-language files by default; --all adds eng and common)
"""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

import yaml

from app.ai.lexicon import FILE_LANG, LEXICON_DIR

LOCAL = ("amh", "amh_latn", "orm", "tir")
COLUMNS = ("id", "language", "pattern", "gloss_en", "reason_code", "status",
           "kind", "weight", "needs_native_review", "reviewer")  # fmt: skip


def export(stems: tuple[str, ...], root: Path, out: Path) -> list[Path]:
    out.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for stem in stems:
        src = root / f"{stem}.yaml"
        data = yaml.safe_load(src.read_text(encoding="utf-8")) if src.is_file() else {}
        path = out / f"{stem}.csv"
        with path.open("w", encoding="utf-8-sig", newline="") as fh:  # BOM: opens cleanly in Excel
            writer = csv.DictWriter(fh, fieldnames=COLUMNS)
            writer.writeheader()
            for e in (data or {}).get("entries", []) or []:
                writer.writerow({
                    "id": e.get("id", ""), "language": FILE_LANG[stem],
                    "pattern": e.get("pattern", ""), "gloss_en": e.get("gloss_en") or "",
                    "reason_code": e.get("reason_code") or "",
                    "status": e.get("status", "proposed"),
                    "kind": e.get("kind", ""), "weight": e.get("weight", ""),
                    "needs_native_review": e.get("needs_native_review", True),
                    "reviewer": e.get("reviewer") or "",
                })  # fmt: skip
        written.append(path)
    return written


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--all", action="store_true", help="include eng and common")
    parser.add_argument("--out", type=Path, default=Path("reports/lexicon_review"))
    args = parser.parse_args()
    stems = tuple(FILE_LANG) if args.all else LOCAL
    for path in export(stems, LEXICON_DIR, args.out):
        print(f"wrote {path}")


if __name__ == "__main__":
    main()

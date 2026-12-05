"""S7: lexicon files, validation policy, hot reload and the review CSV export."""

from __future__ import annotations

import csv
import os
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from app.ai.lexicon import FILE_LANG, LEXICON_DIR, LexiconError, LexiconStore, load_lexicon
from scripts.export_lexicon_review import COLUMNS, export


def _write(root: Path, stem: str, entries: list[dict[str, object]], **meta: object) -> Path:
    path = root / f"{stem}.yaml"
    body = {"meta": {"language": FILE_LANG[stem], "version": 1, **meta}, "entries": entries}
    path.write_text(yaml.safe_dump(body, allow_unicode=True), encoding="utf-8")
    return path


def _entry(eid: str, **kw: object) -> dict[str, object]:
    base: dict[str, object] = {
        "id": eid, "kind": "regex", "pattern": r"\bzorbak\b", "categories": ["threat"],
        "reason_code": "VIOLENCE_THREAT", "weight": 0.8, "status": "approved",
        "needs_native_review": False,
    }  # fmt: skip
    return {**base, **kw}


def test_shipped_lexicon_loads_and_local_files_are_empty_skeletons() -> None:
    lex = load_lexicon(include_proposed=False)
    assert not lex.unreviewed
    assert len(lex.version) == 12
    assert {e.language for e in lex.entries} == {"*", "en"}
    for stem in ("amh", "amh_latn", "orm", "tir"):
        data = yaml.safe_load((LEXICON_DIR / f"{stem}.yaml").read_text(encoding="utf-8"))
        assert data["meta"]["needs_native_review"] is True
        assert data["entries"] == []  # nothing invented (CLAUDE.md language rules)
    variants = yaml.safe_load((LEXICON_DIR / "variants" / "amh_latn.yaml").read_text("utf-8"))
    assert variants["meta"]["needs_native_review"] is True


def test_prod_loads_approved_only_dev_flags_unreviewed(tmp_path: Path) -> None:
    _write(tmp_path, "eng", [_entry("eng-a-001"), _entry("eng-b-001", status="proposed")])
    prod = load_lexicon(tmp_path, include_proposed=False)
    dev = load_lexicon(tmp_path, include_proposed=True)
    assert [e.id for e in prod.entries] == ["eng-a-001"]
    assert not prod.unreviewed
    assert len(dev.entries) == 2
    assert dev.unreviewed
    assert LexiconStore(tmp_path, app_env="prod").get().unreviewed is False


@pytest.mark.parametrize(
    ("stem", "entry", "message"),
    [
        ("eng", _entry("amh-x-001"), "id must start with eng-"),
        ("amh", _entry("amh-x-001", status="proposed", needs_native_review=True), "gloss_en"),
        ("amh", _entry("amh-x-001", status="proposed", gloss_en="g"), "needs_native_review"),
        ("orm", _entry("orm-x-001", gloss_en="g", needs_native_review=True), "named reviewer"),
        ("eng", _entry("eng-x-001", kind="token", pattern="two words"), "exactly one token"),
    ],
)
def test_validation_policy(
    tmp_path: Path, stem: str, entry: dict[str, object], message: str
) -> None:
    _write(tmp_path, stem, [entry])
    with pytest.raises(LexiconError, match=message):
        load_lexicon(tmp_path, include_proposed=True)


@pytest.mark.parametrize(
    "entry",
    [
        _entry("eng-x-001", pattern="(unclosed"),
        _entry("eng-x-001", reason_code=None),
        _entry("eng-x-001", weight=1.5),
        _entry("eng-x-001", reason_code="NOT_A_CODE"),
        _entry(
            "Bad_ID",
        ),
    ],
)
def test_schema_rejects_bad_entries(tmp_path: Path, entry: dict[str, object]) -> None:
    _write(tmp_path, "eng", [entry])
    with pytest.raises((ValidationError, ValueError)):
        load_lexicon(tmp_path, include_proposed=True)


def test_wrong_meta_language_and_duplicates(tmp_path: Path) -> None:
    path = _write(tmp_path, "eng", [_entry("eng-x-001")])
    path.write_text(path.read_text("utf-8").replace("language: en", "language: am"), "utf-8")
    with pytest.raises(LexiconError, match=r"meta\.language"):
        load_lexicon(tmp_path, include_proposed=True)
    _write(tmp_path, "eng", [_entry("eng-x-001"), _entry("eng-x-001")])
    with pytest.raises(LexiconError, match="duplicate"):
        load_lexicon(tmp_path, include_proposed=True)


def test_hot_reload_in_dev_only(tmp_path: Path) -> None:
    path = _write(tmp_path, "eng", [_entry("eng-a-001")])
    dev, staging = LexiconStore(tmp_path, app_env="dev"), LexiconStore(tmp_path, app_env="staging")
    v1 = dev.get().version
    _write(tmp_path, "eng", [_entry("eng-a-001"), _entry("eng-b-001")])
    st = path.stat()
    os.utime(path, (st.st_atime, st.st_mtime + 5))  # filesystems with coarse mtime
    assert dev.get().version != v1
    assert len(dev.get().entries) == 2
    assert len(staging.get().entries) == 1


def test_export_review_csv(tmp_path: Path) -> None:
    src = tmp_path / "lex"
    src.mkdir()
    _write(src, "amh", [_entry("amh-x-001", status="proposed", needs_native_review=True,
                               gloss_en="synthetic placeholder", pattern="zorbak")])  # fmt: skip
    out = tmp_path / "out"
    paths = export(("amh", "orm"), src, out)
    assert [p.name for p in paths] == ["amh.csv", "orm.csv"]
    with paths[0].open(encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert tuple(rows[0]) == COLUMNS
    assert rows[0]["id"] == "amh-x-001"
    assert rows[0]["language"] == "am"
    assert rows[0]["needs_native_review"] == "True"
    assert rows[0]["status"] == "proposed"
    with paths[1].open(encoding="utf-8-sig", newline="") as fh:
        assert list(csv.DictReader(fh)) == []  # missing file -> header-only CSV

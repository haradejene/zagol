"""S2: locale negotiation and template loading with English fallback + template_missing metric."""

from __future__ import annotations

import io
from pathlib import Path

import pytest

from app.core.i18n import TemplateCatalog, TemplateNotFoundError, negotiate, normalize_lang
from app.core.logging import configure_logging


@pytest.mark.parametrize(
    ("param", "header", "expected"),
    [
        (None, None, "en"),
        ("om", "am", "om"),
        ("xx", "ti;q=0.9, am;q=0.8", "ti"),
        (None, "fr-FR, am-ET;q=0.5, en;q=0.4", "am"),
        (None, "am-Latn", "am"),
        (None, "orm, en;q=0.1", "om"),
        (None, "tir", "ti"),
        (None, "de, fr", "en"),
        (None, "am;q=0, en;q=0.2", "en"),
        (None, "am;q=bogus, om;q=0.3", "om"),
        (None, "en-GB;q=0.5, am;q=0.5", "en"),  # tie keeps header order
    ],
)
def test_negotiate(param: str | None, header: str | None, expected: str) -> None:
    assert negotiate(param, header) == expected


def test_normalize() -> None:
    assert normalize_lang("AM_et") == "am"
    assert normalize_lang("") is None


@pytest.fixture
def catalog(tmp_path: Path) -> TemplateCatalog:
    (tmp_path / "en").mkdir()
    (tmp_path / "am").mkdir()
    (tmp_path / "en" / "common.yaml").write_text(
        "hello: 'Hello $name'\nonly_en: 'English only'\n", encoding="utf-8"
    )
    (tmp_path / "am" / "common.yaml").write_text(
        "hello:\n  text: 'ሰላም $name'\n  needs_native_review: true\n", encoding="utf-8"
    )
    return TemplateCatalog(root=tmp_path)


def test_render_in_language(catalog: TemplateCatalog) -> None:
    r = catalog.get("common", "hello", "am", name="Abeba")
    assert (r.text, r.lang, r.needs_native_review, r.fallback) == ("ሰላም Abeba", "am", True, False)


def test_fallback_to_english_counts_and_logs_no_content(catalog: TemplateCatalog) -> None:
    buf = io.StringIO()
    configure_logging("DEBUG", stream=buf)
    r = catalog.get("common", "only_en", "om")
    assert (r.text, r.lang, r.fallback) == ("English only", "en", True)
    r2 = catalog.get("common", "only_en", "om")
    assert catalog.missing[("om", "common", "only_en")] == 2
    assert r2.fallback
    out = buf.getvalue()
    assert "template_missing" in out
    assert "English only" not in out


def test_missing_everywhere_raises(catalog: TemplateCatalog) -> None:
    with pytest.raises(TemplateNotFoundError):
        catalog.get("common", "nope", "am")


def test_repo_templates_load() -> None:
    assert TemplateCatalog().get("common", "ai_can_be_wrong", "en").text

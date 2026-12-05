"""S9: localized detection templates, startup check, fallback, and crisis copy rules."""

from __future__ import annotations

import io

import pytest

from app.ai.fusion import DangerFlags, DetectResult
from app.ai.reasons import CATEGORIES, ReasonCode, Severity
from app.ai.templates import (
    REQUIRED_DETECT_KEYS,
    render_explanation,
    verify_required_templates,
)
from app.core.i18n import TemplateCatalog
from app.core.logging import configure_logging


def _result(
    *,
    cats: dict[str, float] | None = None,
    sev: Severity = Severity.HIGH,
    codes: tuple[str, ...] = ("PAYMENT_DEMAND", "PHOTO_EXPOSURE_THREAT"),
    lang: str = "en",
    abstain: bool = False,
    needs_care: bool = False,
    danger: DangerFlags | None = None,
) -> DetectResult:
    return DetectResult(
        categories=cats if cats is not None else {"sextortion": 0.9},
        severity=sev,
        confidence=0.88,
        reason_codes=codes,
        spans=(),
        language=lang,
        script="latin",
        is_quote_or_report=False,
        needs_care=needs_care,
        abstain=abstain,
        sources_used=("rules", "stage1", "stage2"),
        danger=danger,
    )


def test_startup_verification_checks_all_english_keys_and_logs_local_missing() -> None:
    buf = io.StringIO()
    configure_logging("DEBUG", stream=buf)
    catalog = TemplateCatalog()
    missing = verify_required_templates(catalog)
    assert len(REQUIRED_DETECT_KEYS) >= 60
    assert set(missing) == {"am", "om", "ti"}
    for lang in ("am", "om", "ti"):
        assert len(missing[lang]) == len(REQUIRED_DETECT_KEYS)
    assert "template_missing" in buf.getvalue()


@pytest.mark.parametrize("code", [str(r) for r in ReasonCode])
def test_every_reason_code_renders_from_english_templates(code: str) -> None:
    catalog = TemplateCatalog()
    exp = render_explanation(_result(codes=(code,)), catalog, "en")
    assert exp.reasons
    assert exp.reasons[0]
    assert not exp.fallback
    assert not exp.needs_native_review


@pytest.mark.parametrize("cat", ["general", *CATEGORIES])
@pytest.mark.parametrize("sev", [Severity.LOW, Severity.MEDIUM, Severity.HIGH, Severity.CRITICAL])
def test_guidance_rules_never_advise_paying_never_blame_and_include_core_steps(
    cat: str, sev: Severity
) -> None:
    catalog = TemplateCatalog()
    cats = {} if cat == "general" else {cat: 0.8}
    exp = render_explanation(_result(cats=cats, sev=sev, codes=()), catalog, "en")
    combined = f"{exp.guidance} {exp.core_safety or ''}".lower()
    assert "do not pay" in combined
    assert "do not delete" in combined
    assert "save evidence" in combined
    assert "not to blame" in combined
    assert "ai can be wrong" in exp.disclaimer.lower()
    assert "88%" in exp.disclaimer
    assert "7711" in exp.helplines
    assert "991" in exp.helplines
    assert "TODO: verify" in exp.helplines
    assert exp.quick_exit_tip
    assert exp.audio_ids
    if cat == "sextortion":
        assert "code red" in exp.guidance.lower()
        assert exp.code_red is not None
        assert "code red" in exp.code_red.lower()


def test_danger_and_abstain_and_degraded_notices() -> None:
    catalog = TemplateCatalog()
    exp = render_explanation(
        _result(
            sev=Severity.CRITICAL,
            abstain=True,
            needs_care=True,
            danger=DangerFlags(self_harm=True, imminent_violence=True),
        ),
        catalog,
        "en",
        degraded=True,
        unreviewed=True,
    )
    assert exp.danger_protocol is not None
    assert "danger protocol" in exp.danger_protocol.lower()
    assert exp.abstain_notice is not None
    assert exp.needs_care_notice is not None
    assert exp.degraded_notice is not None
    assert exp.unreviewed_notice is not None


@pytest.mark.parametrize("lang", ["am", "om", "ti"])
def test_local_language_skeletons_fall_back_to_english_and_flag_review(lang: str) -> None:
    catalog = TemplateCatalog()
    exp = render_explanation(_result(lang=lang), catalog, lang)
    assert exp.language == lang
    assert exp.fallback is True
    assert exp.needs_native_review is True
    assert "Why we flagged this:" in exp.why_flagged

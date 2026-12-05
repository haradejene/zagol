"""Template-based explanations and survivor guidance (AI_SPEC section 9, CLAUDE.md rule 6 & 7).

The model classifies and selects reason codes; human-written templates in `data/templates/`
produce every word the survivor reads. Missing local-language entries fall back to English
and record `template_missing` without logging content.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from app.ai.fusion import DetectResult
from app.ai.reasons import CATEGORIES, ReasonCode, Severity
from app.core.i18n import SUPPORTED, Lang, Rendered, TemplateCatalog, normalize_lang
from app.core.logging import get_logger

log = get_logger(__name__)

NAMESPACE: Final = "detect"
SEVERITY_LABELS: Final = ("none", "low", "medium", "high", "critical")
GUIDANCE_CATEGORIES: Final = ("general", *CATEGORIES)

REQUIRED_DETECT_KEYS: Final[tuple[str, ...]] = (
    "explain_header",
    "explain_none",
    "abstain_notice",
    "needs_care_notice",
    "degraded_notice",
    "unreviewed_notice",
    "core_safety_steps",
    "code_red_prompt",
    "danger_protocol",
    "disclaimer",
    "quick_exit_tip",
    "helplines",
    *(f"explain.{code}" for code in ReasonCode),
    *(f"guidance.{cat}.{sev}" for cat in GUIDANCE_CATEGORIES for sev in SEVERITY_LABELS),
)


@dataclass(frozen=True, slots=True)
class RenderedExplanation:
    why_flagged: str
    reasons: tuple[str, ...]
    guidance: str
    core_safety: str | None
    code_red: str | None
    danger_protocol: str | None
    abstain_notice: str | None
    needs_care_notice: str | None
    degraded_notice: str | None
    unreviewed_notice: str | None
    disclaimer: str
    quick_exit_tip: str
    helplines: str
    audio_ids: tuple[str, ...]
    language: Lang
    fallback: bool
    needs_native_review: bool


def verify_required_templates(catalog: TemplateCatalog) -> dict[Lang, list[str]]:
    """Verify required English keys (fail fast) and report missing local-language keys."""
    for key in REQUIRED_DETECT_KEYS:
        catalog.get(NAMESPACE, key, "en", confidence_pct=0)

    missing_by_lang: dict[Lang, list[str]] = {}
    for lang in SUPPORTED:
        if lang == "en":
            continue
        missing: list[str] = []
        for key in REQUIRED_DETECT_KEYS:
            r = catalog.get_unlogged(NAMESPACE, key, lang, confidence_pct=0)
            if r.fallback:
                missing.append(key)
        missing_by_lang[lang] = missing
        if missing:
            # One line per language: a line per key buried real startup errors in deploy logs.
            log.warning(
                "template_missing",
                lang=lang,
                namespace=NAMESPACE,
                missing_count=len(missing),
                required_count=len(REQUIRED_DETECT_KEYS),
            )
    return missing_by_lang


def _pick_guidance_category(result: DetectResult) -> str:
    if not result.categories:
        return "general"
    top = max(result.categories, key=lambda c: result.categories[c])
    return top if top in CATEGORIES else "general"


def render_explanation(
    result: DetectResult,
    catalog: TemplateCatalog,
    lang: str | None = None,
    *,
    degraded: bool = False,
    unreviewed: bool = False,
) -> RenderedExplanation:
    """Assemble survivor-facing explanation and guidance strictly from localized templates."""
    target_lang: Lang = normalize_lang(lang) or normalize_lang(result.language) or "en"
    confidence_pct = round(result.confidence * 100)
    used_items: list[Rendered] = []

    def _get(key: str) -> Rendered:
        r = catalog.get(NAMESPACE, key, target_lang, confidence_pct=confidence_pct)
        used_items.append(r)
        return r

    header = _get("explain_header")
    reason_texts: list[str] = []
    for code in result.reason_codes:
        r = _get(f"explain.{code}")
        reason_texts.append(r.text)

    if reason_texts:
        why_flagged = f"{header.text} " + " ".join(reason_texts)
    else:
        none_r = _get("explain_none")
        why_flagged = f"{header.text} {none_r.text}"

    top_cat = _pick_guidance_category(result)
    sev_label = result.severity.label
    guidance_r = _get(f"guidance.{top_cat}.{sev_label}")

    core_safety_r = _get("core_safety_steps") if result.severity > Severity.NONE else None
    is_sextortion = "sextortion" in result.categories or any(
        c in ("PAYMENT_DEMAND", "PHOTO_EXPOSURE_THREAT", "SEXUAL_COERCION")
        for c in result.reason_codes
    )
    code_red_r = (
        _get("code_red_prompt") if (is_sextortion and result.severity > Severity.NONE) else None
    )

    has_danger = bool(
        result.danger is not None and (result.danger.self_harm or result.danger.imminent_violence)
    )
    danger_r = _get("danger_protocol") if has_danger else None

    abstain_r = _get("abstain_notice") if result.abstain else None
    needs_care_r = _get("needs_care_notice") if result.needs_care else None
    degraded_r = _get("degraded_notice") if degraded else None
    unreviewed_r = _get("unreviewed_notice") if unreviewed else None

    disclaimer_r = _get("disclaimer")
    quick_exit_r = _get("quick_exit_tip")
    helplines_r = _get("helplines")

    audio_ids: list[str] = []
    seen_audio: set[str] = set()
    for item in used_items:
        if item.audio_id and item.audio_id not in seen_audio:
            seen_audio.add(item.audio_id)
            audio_ids.append(item.audio_id)

    fallback = any(item.fallback for item in used_items)
    needs_review = any(item.needs_native_review for item in used_items) or (
        target_lang != "en" and fallback
    )

    return RenderedExplanation(
        why_flagged=why_flagged,
        reasons=tuple(reason_texts),
        guidance=guidance_r.text,
        core_safety=core_safety_r.text if core_safety_r else None,
        code_red=code_red_r.text if code_red_r else None,
        danger_protocol=danger_r.text if danger_r else None,
        abstain_notice=abstain_r.text if abstain_r else None,
        needs_care_notice=needs_care_r.text if needs_care_r else None,
        degraded_notice=degraded_r.text if degraded_r else None,
        unreviewed_notice=unreviewed_r.text if unreviewed_r else None,
        disclaimer=disclaimer_r.text,
        quick_exit_tip=quick_exit_r.text,
        helplines=helplines_r.text,
        audio_ids=tuple(audio_ids),
        language=target_lang,
        fallback=fallback,
        needs_native_review=needs_review,
    )

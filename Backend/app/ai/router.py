"""Detection and model-distribution endpoints (ARCHITECTURE section 6, AI_SPEC sections 5-9).

- `GET /models/stage1/manifest`: signed manifest (Ed25519 over the exact manifest text).
- `GET /models/stage1/latest`: manifest + signature + every model file as text, gzip if accepted.
- `POST /detect`: anonymous; rules + Stage 1 only; nothing is stored or logged.
- `POST /detect/redact-preview`: returns the redacted text and placeholder metadata for consent.
- `POST /detect/deep`: consented Stage 2 on redacted text + fusion + template guidance; falls back
  to Stage 1 (`degraded: true`) on any LLM failure or kill switch.
- `POST /detect/screenshot`: consented server OCR fallback (`tesseract stdin stdout`, in-memory,
  EXIF-stripped), returning extracted text and optional `/detect/deep` analysis.
"""

from __future__ import annotations

import time
from collections.abc import Sequence
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Request, Response, UploadFile
from pydantic import BaseModel, ConfigDict, Field

from app.ai.detect import DeepDetectOutcome, Detector, DetectorHolder, Stage1Bundle
from app.ai.langid import identify
from app.ai.llm import LLMGateway
from app.ai.normalize import normalize
from app.ai.ocr import OcrRunner, validate_and_strip_image
from app.ai.redaction import redact
from app.ai.templates import render_explanation
from app.auth.deps import SettingsDep
from app.core.errors import ProblemError
from app.core.i18n import Lang, TemplateCatalog, negotiate
from app.core.logging import get_logger
from app.core.ratelimit import rate_limit

log = get_logger(__name__)
router = APIRouter(tags=["detection"])

MAX_TEXT = 5000


class DetectIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=MAX_TEXT, description="Message text. Not stored.")


class RedactPreviewIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=MAX_TEXT, description="Message text. Not stored.")
    names_to_hide: list[str] = Field(
        default_factory=list,
        max_length=20,
        description="Optional names supplied by the user to redact.",
    )


class RedactPlaceholderModel(BaseModel):
    placeholder: str
    kind: str
    start: int
    end: int


class RedactPreviewOut(BaseModel):
    redacted_text: str = Field(description="Exact text that would be sent to Stage-2 LLM.")
    counts: dict[str, int]
    placeholders: list[RedactPlaceholderModel]


class DeepDetectIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=MAX_TEXT, description="Message text. Not stored.")
    consent: bool = Field(
        default=False,
        description="Must be true to send redacted text to Stage 2.",
    )
    names_to_hide: list[str] = Field(
        default_factory=list,
        max_length=20,
        description="Optional names to redact before Stage 2.",
    )
    lang: str | None = Field(
        default=None,
        max_length=16,
        description="Preferred response language (`en`, `am`, `om`, `ti`).",
    )


class SpanModel(BaseModel):
    start: int = Field(description="Offset in the submitted text (code points), inclusive")
    end: int = Field(description="Offset in the submitted text, exclusive")
    reason_code: str | None
    signal: str | None


class DangerModel(BaseModel):
    self_harm: bool
    imminent_violence: bool


class ExplanationModel(BaseModel):
    why_flagged: str
    reasons: list[str]
    guidance: str
    core_safety: str | None = None
    code_red: str | None = None
    danger_protocol: str | None = None
    abstain_notice: str | None = None
    needs_care_notice: str | None = None
    degraded_notice: str | None = None
    unreviewed_notice: str | None = None
    disclaimer: str
    quick_exit_tip: str
    helplines: str
    audio_ids: list[str]
    language: str
    fallback: bool
    needs_native_review: bool


class DetectResultModel(BaseModel):
    categories: dict[str, float] = Field(description="Blended category scores (0..1)")
    severity: str = Field(description="none | low | medium | high | critical")
    confidence: float
    reason_codes: list[str]
    spans: list[SpanModel] = Field(description="Offsets only; the text is never echoed")
    language: str
    script: str
    is_quote_or_report: bool
    needs_care: bool
    abstain: bool = Field(description="True when the result is too uncertain to show as a verdict")
    sources_used: list[str]
    model_versions: dict[str, str]
    danger: DangerModel | None = None


class DeepDetectResultModel(DetectResultModel):
    degraded: bool = Field(
        description="True when Stage 2 failed, timed out, or was disabled and Stage 1 was used."
    )
    degraded_reason: str | None = None
    redaction_counts: dict[str, int]
    explanation: ExplanationModel


class ScreenshotDetectOut(BaseModel):
    extracted_text: str
    language: str
    script: str
    width: int
    height: int
    confirm_required: bool
    analysis: DeepDetectResultModel | None = None


class ManifestOut(BaseModel):
    manifest: str = Field(description="Exact manifest.json text; verify the signature over it")
    signature: str = Field(description="Base64 Ed25519 signature")
    key_id: str = Field(description="First 16 hex chars of sha256(public key)")


def get_detector(request: Request) -> Detector:
    holder: DetectorHolder = request.app.state.detector
    return holder.get()


def get_llm(request: Request) -> LLMGateway:
    gateway: LLMGateway = request.app.state.llm
    return gateway


def get_templates(request: Request) -> TemplateCatalog:
    catalog: TemplateCatalog = request.app.state.templates
    return catalog


DetectorDep = Annotated[Detector, Depends(get_detector)]
LLMDep = Annotated[LLMGateway, Depends(get_llm)]
TemplatesDep = Annotated[TemplateCatalog, Depends(get_templates)]


def _bundle(detector: Detector) -> Stage1Bundle:
    if detector.stage1 is None:
        raise ProblemError(503, "stage1_unavailable", detail="No verified Stage-1 model is loaded.")
    return detector.stage1


@router.get("/models/stage1/manifest", response_model=ManifestOut)
def stage1_manifest(detector: DetectorDep, response: Response) -> ManifestOut:
    b = _bundle(detector)
    response.headers["Cache-Control"] = "no-cache"
    response.headers["ETag"] = f'"{b.model.manifest["sha256"]}"'
    return ManifestOut(manifest=b.manifest_text, signature=b.signature, key_id=b.key_id)


@router.get(
    "/models/stage1/latest",
    responses={200: {"description": "JSON {manifest, signature, key_id, files{name: text}}"}},
)
def stage1_latest(detector: DetectorDep, request: Request) -> Response:
    b = _bundle(detector)
    etag = f'"{b.model.manifest["sha256"]}"'
    headers = {"Cache-Control": "no-cache", "ETag": etag, "Vary": "Accept-Encoding"}
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    if "gzip" in request.headers.get("accept-encoding", "").lower():
        headers["Content-Encoding"] = "gzip"
        return Response(b.latest_gzip, media_type="application/json", headers=headers)
    return Response(b.latest_json, media_type="application/json", headers=headers)


@router.post(
    "/detect",
    response_model=DetectResultModel,
    dependencies=[Depends(rate_limit("detect", limit=60, window_s=60))],
    summary="Anonymous detection (rules + Stage 1). Nothing is stored.",
)
def detect(body: DetectIn, detector: DetectorDep) -> DetectResultModel:
    started = time.perf_counter()
    r = detector.detect(body.text)
    log.info("detect", size=len(body.text), ms=round((time.perf_counter() - started) * 1000, 1))
    return DetectResultModel(
        categories=r.categories,
        severity=r.severity.label,
        confidence=r.confidence,
        reason_codes=list(r.reason_codes),
        spans=[
            SpanModel(start=s.start, end=s.end, reason_code=s.reason_code, signal=s.signal)
            for s in r.spans
        ],
        language=r.language,
        script=r.script,
        is_quote_or_report=r.is_quote_or_report,
        needs_care=r.needs_care,
        abstain=r.abstain,
        sources_used=list(r.sources_used),
        model_versions=r.model_versions,
        danger=(
            DangerModel(self_harm=r.danger.self_harm, imminent_violence=r.danger.imminent_violence)
            if r.danger is not None
            else None
        ),
    )


@router.post(
    "/detect/redact-preview",
    response_model=RedactPreviewOut,
    dependencies=[Depends(rate_limit("detect_redact", limit=60, window_s=60))],
    summary="Preview PII redaction before consenting to Stage-2 deep detection.",
)
def detect_redact_preview(body: RedactPreviewIn) -> RedactPreviewOut:
    started = time.perf_counter()
    red = redact(body.text, names_to_hide=body.names_to_hide)
    log.info(
        "detect_redact_preview",
        size=len(body.text),
        redacted_count=len(red.spans),
        ms=round((time.perf_counter() - started) * 1000, 1),
    )
    return RedactPreviewOut(
        redacted_text=red.redacted,
        counts=red.counts,
        placeholders=[
            RedactPlaceholderModel(
                placeholder=sp.placeholder, kind=sp.kind, start=sp.start, end=sp.end
            )
            for sp in red.spans
        ],
    )


def _build_deep_result(
    outcome: DeepDetectOutcome,
    templates: TemplateCatalog,
    lang: Lang,
) -> DeepDetectResultModel:
    r = outcome.result
    exp = render_explanation(
        r,
        templates,
        lang,
        degraded=outcome.degraded,
        unreviewed=outcome.unreviewed,
    )
    return DeepDetectResultModel(
        categories=r.categories,
        severity=r.severity.label,
        confidence=r.confidence,
        reason_codes=list(r.reason_codes),
        spans=[
            SpanModel(start=s.start, end=s.end, reason_code=s.reason_code, signal=s.signal)
            for s in r.spans
        ],
        language=r.language,
        script=r.script,
        is_quote_or_report=r.is_quote_or_report,
        needs_care=r.needs_care,
        abstain=r.abstain,
        sources_used=list(r.sources_used),
        model_versions=r.model_versions,
        danger=(
            DangerModel(self_harm=r.danger.self_harm, imminent_violence=r.danger.imminent_violence)
            if r.danger is not None
            else None
        ),
        degraded=outcome.degraded,
        degraded_reason=outcome.degraded_reason,
        redaction_counts=outcome.redaction_counts,
        explanation=ExplanationModel(
            why_flagged=exp.why_flagged,
            reasons=list(exp.reasons),
            guidance=exp.guidance,
            core_safety=exp.core_safety,
            code_red=exp.code_red,
            danger_protocol=exp.danger_protocol,
            abstain_notice=exp.abstain_notice,
            needs_care_notice=exp.needs_care_notice,
            degraded_notice=exp.degraded_notice,
            unreviewed_notice=exp.unreviewed_notice,
            disclaimer=exp.disclaimer,
            quick_exit_tip=exp.quick_exit_tip,
            helplines=exp.helplines,
            audio_ids=list(exp.audio_ids),
            language=exp.language,
            fallback=exp.fallback,
            needs_native_review=exp.needs_native_review,
        ),
    )


async def _run_deep_pipeline(
    text: str,
    *,
    names_to_hide: Sequence[str],
    requested_lang: str | None,
    accept_language: str | None,
    detector: Detector,
    llm: LLMGateway,
    templates: TemplateCatalog,
) -> tuple[DeepDetectOutcome, DeepDetectResultModel]:
    lang = negotiate(requested_lang, accept_language)
    outcome = await detector.detect_deep(text, llm, names_to_hide=names_to_hide)
    return outcome, _build_deep_result(outcome, templates, lang)


@router.post(
    "/detect/deep",
    response_model=DeepDetectResultModel,
    dependencies=[Depends(rate_limit("detect_deep", limit=30, window_s=60))],
    summary="Consented deep detection (redacted Stage 2 + rules + Stage 1 fusion + templates).",
)
async def detect_deep(
    body: DeepDetectIn,
    request: Request,
    detector: DetectorDep,
    llm: LLMDep,
    templates: TemplatesDep,
) -> DeepDetectResultModel:
    if not body.consent:
        raise ProblemError(
            403,
            "consent_required",
            detail="Explicit consent is required for deep detection.",
            extra={"purpose": "deep_check"},
        )
    started = time.perf_counter()
    outcome, response = await _run_deep_pipeline(
        body.text,
        names_to_hide=body.names_to_hide,
        requested_lang=body.lang,
        accept_language=request.headers.get("accept-language"),
        detector=detector,
        llm=llm,
        templates=templates,
    )
    log.info(
        "detect_deep",
        size=len(body.text),
        degraded=outcome.degraded,
        ms=round((time.perf_counter() - started) * 1000, 1),
    )
    return response


@router.post(
    "/detect/screenshot",
    response_model=ScreenshotDetectOut,
    dependencies=[Depends(rate_limit("detect_screenshot", limit=15, window_s=600))],
    summary="Consented server OCR fallback returning extracted text and optional deep analysis.",
)
async def detect_screenshot(
    request: Request,
    settings: SettingsDep,
    detector: DetectorDep,
    llm: LLMDep,
    templates: TemplatesDep,
    file: Annotated[UploadFile, File(...)],
    consent_send_image: Annotated[bool, Form()] = False,
    run_analysis: Annotated[bool, Form()] = True,
    confirmed_text: Annotated[str | None, Form()] = None,
    names_to_hide: Annotated[list[str] | None, Form()] = None,
    lang: Annotated[str | None, Form()] = None,
) -> ScreenshotDetectOut:
    """Server OCR fallback (FR-DET-10).

    Requires explicit `consent_send_image=true`. Processes the image strictly in memory, strips
    EXIF/metadata, runs `tesseract stdin stdout -l amh+tir+eng`, returns `extracted_text` so she
    can confirm it, and optionally runs the `/detect/deep` pipeline. Nothing is ever stored.
    """
    if not settings.ocr_enabled:
        raise ProblemError(503, "ocr_disabled", detail="Server OCR fallback is disabled.")
    if not consent_send_image:
        raise ProblemError(403, "consent_required", extra={"purpose": "ocr_fallback"})

    started = time.perf_counter()
    raw = await file.read()
    stripped = validate_and_strip_image(
        raw,
        content_type=file.content_type,
        max_bytes=settings.ocr_max_bytes,
    )
    runner: OcrRunner = request.app.state.ocr_runner
    extracted_text = await runner.extract_text(
        stripped.png_bytes,
        timeout_s=settings.ocr_timeout_s,
    )

    text_for_eval = confirmed_text if confirmed_text is not None else extracted_text
    lid = identify(normalize(text_for_eval))

    analysis: DeepDetectResultModel | None = None
    if run_analysis and text_for_eval.strip():
        _outcome, analysis = await _run_deep_pipeline(
            text_for_eval[:MAX_TEXT],
            names_to_hide=names_to_hide or (),
            requested_lang=lang,
            accept_language=request.headers.get("accept-language"),
            detector=detector,
            llm=llm,
            templates=templates,
        )

    log.info(
        "screenshot_ocr_processed",
        width=stripped.width,
        height=stripped.height,
        analyzed=analysis is not None,
        ms=round((time.perf_counter() - started) * 1000, 1),
    )
    return ScreenshotDetectOut(
        extracted_text=extracted_text,
        language=lid.lang,
        script=lid.script,
        width=stripped.width,
        height=stripped.height,
        confirm_required=analysis is None,
        analysis=analysis,
    )

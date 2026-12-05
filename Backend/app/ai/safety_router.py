"""Pile-on, extractor, "read it for me" and Danger Protocol endpoints (AI_SPEC 10, 11, 14, 17).

- `POST /detect/pileon`: up to 500 comments -> ranked near-duplicate clusters + neutral summary.
- `POST /ai/extract`: consented; suggested case facts (always `suggestion: true`).
- `POST /ai/summarize-safe`: consented; neutral, non-graphic summary built from templates only.
- `POST /danger/assess`: rules first; `urgent` returns the Danger Protocol with no LLM call.

Nothing is stored; logs carry sizes, counts, timings and levels only.
"""

from __future__ import annotations

import time
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.ai.danger import DangerAssessment, assess_danger
from app.ai.extract import THREAT_SUMMARY_KEYS, extract_facts
from app.ai.pileon import MAX_COMMENTS, cluster_comments
from app.ai.reasons import ReasonCode
from app.ai.redaction import redact
from app.ai.router import MAX_TEXT, DetectorDep, LLMDep, TemplatesDep
from app.core.errors import ProblemError
from app.core.i18n import Lang, TemplateCatalog, negotiate
from app.core.logging import get_logger
from app.core.ratelimit import rate_limit

log = get_logger(__name__)
router = APIRouter(tags=["detection"])

Comment = Annotated[str, StringConstraints(min_length=1, max_length=1000)]
SUMMARY_ORDER = tuple(str(c) for c in ReasonCode)  # stable sentence order


def _consent(given: bool, purpose: str) -> None:
    if not given:
        raise ProblemError(
            403,
            "consent_required",
            detail="Explicit consent is required.",
            extra={"purpose": purpose},
        )


def _lang(requested: str | None, request: Request) -> Lang:
    return negotiate(requested, request.headers.get("accept-language"))


# ---------------------------------------------------------------- pile-on


class PileOnIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    comments: list[Comment] = Field(
        min_length=1, max_length=MAX_COMMENTS, description="Client-parsed comments. Not stored."
    )
    top_n: int = Field(default=10, ge=1, le=50)
    lang: str | None = Field(default=None, max_length=16)


class ClusterOut(BaseModel):
    rep_redacted_text: str = Field(description="Most severe member, with personal data redacted")
    count: int
    categories: list[str]
    severity: str


class PileOnOut(BaseModel):
    total: int
    near_identical: int
    threats: int
    cluster_count: int
    clusters: list[ClusterOut] = Field(description="Ranked: most severe and largest first")
    summary: str = Field(description="Neutral template summary")


@router.post(
    "/detect/pileon",
    response_model=PileOnOut,
    dependencies=[Depends(rate_limit("detect_pileon", limit=10, window_s=60))],
    summary="Group and rank many comments so she does not have to read them. Nothing is stored.",
)
def detect_pileon(
    body: PileOnIn, request: Request, detector: DetectorDep, templates: TemplatesDep
) -> PileOnOut:
    started = time.perf_counter()
    res = cluster_comments(body.comments, detector, top_n=body.top_n)
    summary = templates.get(
        "summary",
        "pileon",
        _lang(body.lang, request),
        total=res.total,
        near_identical=res.near_identical,
        threats=res.threats,
    ).text
    log.info(
        "detect_pileon",
        comments=res.total,
        clusters=res.cluster_count,
        ms=round((time.perf_counter() - started) * 1000, 1),
    )
    return PileOnOut(
        total=res.total,
        near_identical=res.near_identical,
        threats=res.threats,
        cluster_count=res.cluster_count,
        clusters=[
            ClusterOut(
                rep_redacted_text=c.rep_redacted_text,
                count=c.count,
                categories=list(c.categories),
                severity=c.severity.label,
            )
            for c in res.clusters
        ],
        summary=summary,
    )


# ---------------------------------------------------------------- extract + summarize


class ConsentedTextIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=MAX_TEXT, description="Message text. Not stored.")
    consent: bool = Field(default=False, description="Must be true (server-side processing).")
    names_to_hide: list[str] = Field(default_factory=list, max_length=20)
    lang: str | None = Field(default=None, max_length=16)


class ExtractOut(BaseModel):
    suggestion: Literal[True] = Field(
        default=True, description="Always true: every field is a suggestion she reviews and edits"
    )
    notice: str
    platform_guess: str | None
    sender_handle: str | None
    amounts: list[str]
    deadlines: list[str]
    threat_summary_key: str = Field(description=f"One of: {', '.join(THREAT_SUMMARY_KEYS)}")
    timestamps_found: list[str]
    degraded: bool = Field(description="True when Stage 2 was unavailable (rules + Stage 1 only)")


@router.post(
    "/ai/extract",
    response_model=ExtractOut,
    dependencies=[Depends(rate_limit("ai_extract", limit=30, window_s=60))],
    summary="Consented: suggest case facts (platform, sender, amounts, deadlines). Not stored.",
)
async def ai_extract(
    body: ConsentedTextIn,
    request: Request,
    detector: DetectorDep,
    llm: LLMDep,
    templates: TemplatesDep,
) -> ExtractOut:
    _consent(body.consent, "extract")
    outcome = await detector.detect_deep(body.text, llm, names_to_hide=body.names_to_hide)
    r = outcome.result
    red = redact(body.text, names_to_hide=body.names_to_hide)
    facts = extract_facts(
        body.text,
        red,
        [(s.start, s.end, s.reason_code, s.signal) for s in r.spans],
        r.reason_codes,
    )
    log.info("ai_extract", size=len(body.text), degraded=outcome.degraded)
    return ExtractOut(
        notice=templates.get("summary", "extract_notice", _lang(body.lang, request)).text,
        platform_guess=facts.platform_guess,
        sender_handle=facts.sender_handle,
        amounts=list(facts.amounts),
        deadlines=list(facts.deadlines),
        threat_summary_key=facts.threat_summary_key,
        timestamps_found=list(facts.timestamps_found),
        degraded=outcome.degraded,
    )


class SummaryOut(BaseModel):
    summary: str = Field(description="Neutral, non-graphic; composed from templates only")
    sentences: list[str]
    severity: str
    language: str
    degraded: bool


def compose_summary(
    reason_codes: tuple[str, ...],
    amounts: tuple[str, ...],
    deadlines: tuple[str, ...],
    is_quote: bool,
    templates: TemplateCatalog,
    lang: Lang,
) -> list[str]:
    def t(key: str, **params: object) -> str:
        return templates.get("summary", key, lang, **params).text

    sentences = [t("intro")]
    codes = [c for c in SUMMARY_ORDER if c in reason_codes and c != "BENIGN_QUOTE"]
    if is_quote:
        sentences.append(t("quote"))
    sentences += [t(f"code.{c}") for c in codes]
    if not codes:
        sentences.append(t("none"))
    if amounts:
        sentences.append(t("amounts", amounts=", ".join(redact(a).redacted for a in amounts)))
    if deadlines:
        sentences.append(t("deadlines", deadlines=", ".join(redact(d).redacted for d in deadlines)))
    return sentences


@router.post(
    "/ai/summarize-safe",
    response_model=SummaryOut,
    dependencies=[Depends(rate_limit("ai_summarize", limit=30, window_s=60))],
    summary='Consented "read it for me": a neutral summary so she need not re-read abuse.',
)
async def ai_summarize_safe(
    body: ConsentedTextIn,
    request: Request,
    detector: DetectorDep,
    llm: LLMDep,
    templates: TemplatesDep,
) -> SummaryOut:
    _consent(body.consent, "summarize_safe")
    lang = _lang(body.lang, request)
    outcome = await detector.detect_deep(body.text, llm, names_to_hide=body.names_to_hide)
    r = outcome.result
    facts = extract_facts(
        body.text,
        redact(body.text, names_to_hide=body.names_to_hide),
        [(s.start, s.end, s.reason_code, s.signal) for s in r.spans],
        r.reason_codes,
    )
    sentences = compose_summary(
        r.reason_codes, facts.amounts, facts.deadlines, r.is_quote_or_report, templates, lang
    )
    log.info("ai_summarize_safe", size=len(body.text), degraded=outcome.degraded)
    return SummaryOut(
        summary=" ".join(sentences),
        sentences=sentences,
        severity=r.severity.label,
        language=lang,
        degraded=outcome.degraded,
    )


# ---------------------------------------------------------------- danger


class DangerIn(ConsentedTextIn):
    consent: bool = Field(
        default=False,
        description="Optional: allow redacted Stage 2 when rules alone are not urgent.",
    )


class ProtocolOut(BaseModel):
    title: str
    danger_protocol: str
    trusted_person: str
    circle_suggestion: str
    self_harm_support: str | None
    helplines: str


class DangerOut(BaseModel):
    level: Literal["none", "concern", "urgent"]
    reasons: list[str]
    suggest_circle_alert: bool
    used_llm: bool
    auto_contacted: Literal[False] = Field(
        default=False, description="Always false: Zagol never contacts anyone for her"
    )
    protocol: ProtocolOut | None = Field(description="Present when level is urgent")
    notice: str | None
    degraded: bool


def build_protocol(a: DangerAssessment, templates: TemplateCatalog, lang: Lang) -> ProtocolOut:
    def t(ns: str, key: str) -> str:
        return templates.get(ns, key, lang).text

    self_harm = any(r in ("self_harm_cue", "stage2_self_harm") for r in a.reasons)
    return ProtocolOut(
        title=t("danger", "protocol_title"),
        danger_protocol=t("detect", "danger_protocol"),
        trusted_person=t("danger", "trusted_person"),
        circle_suggestion=t("danger", "circle_suggestion"),
        self_harm_support=t("danger", "self_harm_support") if self_harm else None,
        helplines=t("detect", "helplines"),
    )


@router.post(
    "/danger/assess",
    response_model=DangerOut,
    dependencies=[Depends(rate_limit("danger_assess", limit=60, window_s=60))],
    summary="Danger level (none | concern | urgent). Urgent never waits for an LLM.",
)
async def danger_assess(
    body: DangerIn,
    request: Request,
    detector: DetectorDep,
    llm: LLMDep,
    templates: TemplatesDep,
) -> DangerOut:
    lang = _lang(body.lang, request)
    fast = detector.detect(body.text)
    a = assess_danger(fast.reason_codes, fast.danger)
    degraded = False
    if a.level != "urgent" and body.consent:
        outcome = await detector.detect_deep(body.text, llm, names_to_hide=body.names_to_hide)
        degraded = outcome.degraded
        deep = outcome.result
        a = assess_danger(
            set(deep.reason_codes) | set(fast.reason_codes), deep.danger, used_llm=not degraded
        )
    log.info("danger_assess", size=len(body.text), used_llm=a.used_llm)  # never the level
    notice = None
    if a.level == "concern":
        notice = templates.get("danger", "concern_notice", lang).text
    elif a.level == "none":
        notice = templates.get("danger", "none_notice", lang).text
    return DangerOut(
        level=a.level,
        reasons=list(a.reasons),
        suggest_circle_alert=a.suggest_circle_alert,
        used_llm=a.used_llm,
        protocol=build_protocol(a, templates, lang) if a.level == "urgent" else None,
        notice=notice,
        degraded=degraded,
    )

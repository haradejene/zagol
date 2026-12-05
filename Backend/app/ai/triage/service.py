"""Admin AI for organisations (AI_SPEC 16, SRS FR-AIA-1..8). Subscription-gated by the router.

Input is transient plaintext decrypted in the advocate's browser; it is never stored or logged.
All model calls go through `LLMGateway` after `redact()`:
- anonymous share: names the advocate lists plus every detected identifier are replaced;
- identified share (her choice, FR-AIA-8): names are kept, contact details are still masked.
Placeholders are restored in memory before the response. Outputs are suggestions only: nothing
is applied to the case until the advocate saves a decision (`PUT .../triage`).

Safety: severity never goes below the item metadata (prefer false alarms); action ids must come
from the fixed catalogue; referral options come from the reviewed directory only.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any, Final, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.advocate.catalogue import action_catalogue, referral_directory
from app.ai.llm import LLMError, LLMGateway
from app.ai.reasons import Severity
from app.ai.redaction import RedactionResult, redact
from app.ai.risk import BAND_ORDER, ItemMeta, score_case

PROMPTS: Final = Path(__file__).resolve().parents[1] / "prompts"
SEVERITIES: Final = ("none", "low", "medium", "high", "critical")
BANDS: Final = BAND_ORDER
SevName = Literal["none", "low", "medium", "high", "critical"]
BandName = Literal["low", "elevated", "high", "critical"]
Lang = Literal["en", "am", "om", "ti"]
LANG_NAMES: Final[dict[str, str]] = {
    "en": "English", "am": "Amharic", "om": "Afaan Oromoo", "ti": "Tigrinya",
}  # fmt: skip
BAND_ACTIONS: Final[dict[str, tuple[str, ...]]] = {
    "low": ("contact_survivor_thread", "preserve_evidence_pack"),
    "elevated": ("contact_survivor_thread", "preserve_evidence_pack", "platform_report_support"),
    "high": ("safety_check_in", "preserve_evidence_pack", "legal_aid_referral"),
    "critical": ("urgent_danger_follow_up", "safety_check_in", "preserve_evidence_pack"),
}


@lru_cache(maxsize=8)
def load_prompt(name: str) -> tuple[str, str]:
    text = (PROMPTS / f"{name}.md").read_text(encoding="utf-8")
    return text, f"{name}-{hashlib.sha256(text.encode()).hexdigest()[:8]}"


@dataclass(frozen=True, slots=True)
class CaseContext:
    """What the server knows about the shared case (metadata only, no content)."""

    share_mode: Literal["anonymous", "identified"]
    case_code: str
    items: Sequence[ItemMeta]
    item_hashes: Mapping[str, str | None] = field(default_factory=dict)  # shared item id -> hash
    now: datetime | None = None


@dataclass(frozen=True, slots=True)
class Text:
    ref: str
    text: str


_TAG: Final = re.compile(
    r"</?\s*(?:items?|catalogue|case_meta|text|output_language|audience|source_language|"
    r"target_language|system|user)\b[^>]*>",
    re.IGNORECASE,
)


def neutralise_tags(text: str) -> str:
    """Untrusted text cannot open or close the prompt delimiters used here."""
    return _TAG.sub(lambda m: m.group().replace("<", "[").replace(">", "]"), text)


_SEP: Final = "\n␞\n"  # record-separator symbol; no redaction pattern matches it


class RedactionSplitError(Exception):
    """Redaction merged two texts (should not happen); the request is refused, not sent."""


class _Redactor:
    """One `redact()` call over all texts of a request, so placeholders are consistent."""

    def __init__(self, ctx: CaseContext, names_to_hide: Sequence[str]) -> None:
        self.names = list(names_to_hide) if ctx.share_mode == "anonymous" else []
        self.mapping: dict[str, str] = {}
        self.redacted = ctx.share_mode == "anonymous"

    def many(self, texts: Sequence[str]) -> list[str]:
        res: RedactionResult = redact(_SEP.join(texts), names_to_hide=self.names)
        parts = res.redacted.split(_SEP)
        if len(parts) != len(texts):
            raise RedactionSplitError
        self.mapping = dict(res.mapping)
        if not self.redacted:  # identified: she chose to be named; contacts stay masked
            for ph in [k for k in self.mapping if k.startswith("[NAME_")]:
                value = self.mapping.pop(ph)
                parts = [x.replace(ph, value) for x in parts]
        return [neutralise_tags(x) for x in parts]

    def restore(self, text: str) -> str:
        for ph, val in self.mapping.items():
            text = text.replace(ph, val)
        return text


def _items_block(red: _Redactor, texts: Sequence[Text]) -> str:
    bodies = red.many([t.text for t in texts])
    body = "\n".join(
        f'<item ref="{t.ref}">\n{b}\n</item>' for t, b in zip(texts, bodies, strict=True)
    )
    return f"<items>\n{body}\n</items>"


def _meta_block(ctx: CaseContext) -> str:
    sevs = [i.severity.name.lower() for i in ctx.items]
    codes = sorted(set().union(*(i.reason_codes for i in ctx.items))) if ctx.items else []
    return (
        f'<case_meta items="{len(ctx.items)}" max_severity="{max(sevs, default="none")}" '
        f'reason_codes="{",".join(codes)}" />'
    )


def _max_sev(a: str, b: str) -> SevName:
    return SEVERITIES[max(SEVERITIES.index(a), SEVERITIES.index(b))]


def _max_band(a: str, b: str) -> BandName:
    return BANDS[max(BANDS.index(a), BANDS.index(b))]


def _baseline(ctx: CaseContext) -> tuple[SevName, BandName]:
    sev = max((i.severity for i in ctx.items), default=Severity.NONE).name.lower()
    risk = score_case(ctx.items, now=ctx.now or datetime.now().astimezone())
    return sev, risk.band  # type: ignore[return-value]


def _clean_actions(ids: Sequence[str]) -> tuple[list[str], int]:
    cat = action_catalogue()
    kept = [a for a in dict.fromkeys(ids) if a in cat]
    return kept, len(ids) - len(kept)


def referral_options(action_ids: Sequence[str], kinds: Sequence[str] = ()) -> list[str]:
    cat = action_catalogue()
    wanted = set(kinds) | {k for a in action_ids if a in cat for k in cat[a].referral_kinds}
    return [e.id for e in referral_directory().values() if e.kind in wanted]


# ---------------------------------------------------------------- triage

_TRIAGE_SCHEMA: Final[dict[str, Any]] = {
    "type": "object",
    "required": ["severity", "reason", "risk_band", "suggested_action_ids",
                 "needs_urgent_attention"],
    "properties": {
        "severity": {"enum": list(SEVERITIES)},
        "reason": {"type": "string", "maxLength": 400},
        "key_item_refs": {"type": "array", "items": {"type": "string"}, "maxItems": 10},
        "risk_band": {"enum": list(BANDS)},
        "suggested_action_ids": {"type": "array", "items": {"type": "string"}, "maxItems": 6},
        "referral_types": {"type": "array", "items": {"type": "string"}, "maxItems": 6},
        "needs_urgent_attention": {"type": "boolean"},
    },
}  # fmt: skip


class TriageLLMOut(BaseModel):
    model_config = ConfigDict(extra="ignore")
    severity: SevName
    reason: str = Field(max_length=400)
    key_item_refs: list[str] = Field(default_factory=list, max_length=10)
    risk_band: BandName
    suggested_action_ids: list[str] = Field(default_factory=list, max_length=6)
    referral_types: list[str] = Field(default_factory=list, max_length=6)
    needs_urgent_attention: bool = False


@dataclass(frozen=True, slots=True)
class TriageResult:
    severity: SevName
    risk_band: BandName
    reason: str | None
    key_item_refs: list[str]
    action_ids: list[str]
    referral_ids: list[str]
    needs_urgent_attention: bool
    degraded: bool
    redacted: bool
    dropped_actions: int
    prompt_version: str


async def triage(
    llm: LLMGateway, ctx: CaseContext, texts: Sequence[Text], names_to_hide: Sequence[str]
) -> TriageResult:
    system, version = load_prompt("triage_v1")
    base_sev, base_band = _baseline(ctx)
    red = _Redactor(ctx, names_to_hide)
    catalogue = ", ".join(action_catalogue())
    user = f"<catalogue>{catalogue}</catalogue>\n{_meta_block(ctx)}\n{_items_block(red, texts)}"
    try:
        out, _ = await llm.call_json(
            system=system, user=user, schema=_TRIAGE_SCHEMA,
            validator=TriageLLMOut.model_validate, tier="smart",
        )  # fmt: skip
    except LLMError:  # any LLM failure falls back to the deterministic triage
        actions = list(BAND_ACTIONS[base_band])
        return TriageResult(
            base_sev, base_band, None, [], actions, referral_options(actions),
            base_band == "critical", True, red.redacted, 0, version,
        )  # fmt: skip
    refs = {t.ref for t in texts}
    actions, dropped = _clean_actions(out.suggested_action_ids)
    band = _max_band(out.risk_band, base_band)
    sev = _max_sev(out.severity, base_sev)
    if not actions:
        actions = list(BAND_ACTIONS[band])
    return TriageResult(
        severity=sev,
        risk_band=band,
        reason=red.restore(out.reason),
        key_item_refs=[r for r in out.key_item_refs if r in refs],
        action_ids=actions,
        referral_ids=referral_options(actions, out.referral_types),
        needs_urgent_attention=out.needs_urgent_attention or band == "critical",
        degraded=False,
        redacted=red.redacted,
        dropped_actions=dropped,
        prompt_version=version,
    )


# ---------------------------------------------------------------- summary


class SummaryLLMOut(BaseModel):
    model_config = ConfigDict(extra="ignore")
    problem: str = Field(max_length=800)
    key_evidence: list[str] = Field(default_factory=list, max_length=8)
    situation: str = Field(max_length=800)


_SUMMARY_SCHEMA: Final[dict[str, Any]] = {
    "type": "object",
    "required": ["problem", "key_evidence", "situation"],
    "properties": {
        "problem": {"type": "string", "maxLength": 800},
        "key_evidence": {"type": "array", "items": {"type": "string"}, "maxItems": 8},
        "situation": {"type": "string", "maxLength": 800},
    },
}


@dataclass(frozen=True, slots=True)
class SummaryResult:
    problem: str
    key_evidence: list[str]
    situation: str
    redacted: bool
    prompt_version: str


async def summarize(
    llm: LLMGateway, ctx: CaseContext, texts: Sequence[Text], names_to_hide: Sequence[str],
    lang: Lang,
) -> SummaryResult:  # fmt: skip
    system, version = load_prompt("summary_v1")
    red = _Redactor(ctx, names_to_hide)
    user = f"<output_language>{LANG_NAMES[lang]}</output_language>\n{_meta_block(ctx)}\n" + (
        _items_block(red, texts)
    )
    out, _ = await llm.call_json(
        system=system, user=user, schema=_SUMMARY_SCHEMA,
        validator=SummaryLLMOut.model_validate, tier="smart",
    )  # fmt: skip
    return SummaryResult(
        red.restore(out.problem),
        [red.restore(e) for e in out.key_evidence],
        red.restore(out.situation),
        red.redacted,
        version,
    )


# ---------------------------------------------------------------- actions


class ActionsLLMOut(BaseModel):
    model_config = ConfigDict(extra="ignore")
    action_ids: list[str] = Field(default_factory=list, max_length=6)
    referral_types: list[str] = Field(default_factory=list, max_length=6)


_ACTIONS_SCHEMA: Final[dict[str, Any]] = {
    "type": "object",
    "required": ["action_ids"],
    "properties": {
        "action_ids": {"type": "array", "items": {"type": "string"}, "maxItems": 6},
        "referral_types": {"type": "array", "items": {"type": "string"}, "maxItems": 6},
    },
}


@dataclass(frozen=True, slots=True)
class ActionsResult:
    action_ids: list[str]
    referral_ids: list[str]
    degraded: bool
    redacted: bool
    dropped_actions: int
    prompt_version: str


async def suggest_actions(
    llm: LLMGateway, ctx: CaseContext, texts: Sequence[Text], names_to_hide: Sequence[str]
) -> ActionsResult:
    system, version = load_prompt("actions_v1")
    _, base_band = _baseline(ctx)
    red = _Redactor(ctx, names_to_hide)
    catalogue = ", ".join(action_catalogue())
    user = f"<catalogue>{catalogue}</catalogue>\n{_meta_block(ctx)}\n{_items_block(red, texts)}"
    try:
        out, _ = await llm.call_json(
            system=system, user=user, schema=_ACTIONS_SCHEMA,
            validator=ActionsLLMOut.model_validate, tier="fast",
        )  # fmt: skip
    except LLMError:  # deterministic fallback
        actions = list(BAND_ACTIONS[base_band])
        return ActionsResult(actions, referral_options(actions), True, red.redacted, 0, version)
    actions, dropped = _clean_actions(out.action_ids)
    if not actions:
        actions = list(BAND_ACTIONS[base_band])
    return ActionsResult(
        actions, referral_options(actions, out.referral_types), False, red.redacted, dropped,
        version,
    )  # fmt: skip


# ---------------------------------------------------------------- report draft


class TimelineEntry(BaseModel):
    when: str = Field(max_length=64)
    what: str = Field(max_length=400)


class ReportLLMOut(BaseModel):
    model_config = ConfigDict(extra="ignore")
    facts: list[str] = Field(max_length=20)
    timeline: list[TimelineEntry] = Field(default_factory=list, max_length=30)
    evidence_notes: dict[str, str] = Field(default_factory=dict)
    requested_action: str = Field(max_length=800)


_REPORT_SCHEMA: Final[dict[str, Any]] = {
    "type": "object",
    "required": ["facts", "timeline", "requested_action"],
    "properties": {
        "facts": {"type": "array", "items": {"type": "string"}, "maxItems": 20},
        "timeline": {
            "type": "array",
            "maxItems": 30,
            "items": {
                "type": "object",
                "required": ["when", "what"],
                "properties": {"when": {"type": "string"}, "what": {"type": "string"}},
            },
        },
        "evidence_notes": {"type": "object", "additionalProperties": {"type": "string"}},
        "requested_action": {"type": "string", "maxLength": 800},
    },
}


@dataclass(frozen=True, slots=True)
class EvidenceLine:
    ref: str
    sha256: str | None
    note: str | None


@dataclass(frozen=True, slots=True)
class ReportResult:
    lang: Lang
    facts: list[str]
    timeline: list[tuple[str, str]]
    evidence: list[EvidenceLine]
    requested_action: str
    confirm_count: int
    redacted: bool
    prompt_version: str


async def draft_report(
    llm: LLMGateway, ctx: CaseContext, texts: Sequence[Text], names_to_hide: Sequence[str],
    lang: Literal["en", "am"], audience: Literal["police", "legal_aid"],
) -> ReportResult:  # fmt: skip
    system, version = load_prompt("report_v1")
    red = _Redactor(ctx, names_to_hide)
    user = (
        f"<output_language>{LANG_NAMES[lang]}</output_language>\n<audience>{audience}</audience>\n"
        f"{_meta_block(ctx)}\n{_items_block(red, texts)}"
    )
    out, _ = await llm.call_json(
        system=system, user=user, schema=_REPORT_SCHEMA,
        validator=ReportLLMOut.model_validate, tier="smart",
    )  # fmt: skip
    # Evidence list comes from the server's metadata (hashes), never from the model.
    evidence = [
        EvidenceLine(ref, ctx.item_hashes.get(ref), red.restore(out.evidence_notes[ref])
                     if ref in out.evidence_notes else None)
        for ref in [t.ref for t in texts]
    ]  # fmt: skip
    facts = [red.restore(f) for f in out.facts]
    timeline = [(red.restore(e.when), red.restore(e.what)) for e in out.timeline]
    action = red.restore(out.requested_action)
    blob = " ".join([*facts, *(f"{w} {x}" for w, x in timeline), action])
    return ReportResult(
        lang, facts, timeline, evidence, action, blob.count("[CONFIRM]"), red.redacted, version
    )


# ---------------------------------------------------------------- translation


class TranslateLLMOut(BaseModel):
    model_config = ConfigDict(extra="ignore")
    translation: str = Field(max_length=12_000)
    uncertain_terms: list[str] = Field(default_factory=list, max_length=20)


_TRANSLATE_SCHEMA: Final[dict[str, Any]] = {
    "type": "object",
    "required": ["translation"],
    "properties": {
        "translation": {"type": "string"},
        "uncertain_terms": {"type": "array", "items": {"type": "string"}, "maxItems": 20},
    },
}


class PlaceholderMismatchError(Exception):
    """The translation dropped or invented a placeholder; the output is not trusted."""


@dataclass(frozen=True, slots=True)
class TranslateResult:
    translation: str
    uncertain_terms: list[str]
    needs_native_review: bool
    redacted: bool
    prompt_version: str


async def translate(
    llm: LLMGateway, ctx: CaseContext, text: str, names_to_hide: Sequence[str],
    source: Lang | None, target: Lang,
) -> TranslateResult:  # fmt: skip
    system, version = load_prompt("translate_v1")
    red = _Redactor(ctx, names_to_hide)
    body = red.many([text])[0]
    src = LANG_NAMES[source] if source else "auto-detect"
    user = (
        f"<source_language>{src}</source_language>\n"
        f"<target_language>{LANG_NAMES[target]}</target_language>\n<text>\n{body}\n</text>"
    )
    out, _ = await llm.call_json(
        system=system, user=user, schema=_TRANSLATE_SCHEMA,
        validator=TranslateLLMOut.model_validate, tier="smart",
    )  # fmt: skip
    for ph in red.mapping:
        if out.translation.count(ph) != body.count(ph):
            raise PlaceholderMismatchError(ph)
    return TranslateResult(
        red.restore(out.translation),
        [red.restore(u) for u in out.uncertain_terms],
        target != "en" or source not in (None, "en"),
        red.redacted,
        version,
    )

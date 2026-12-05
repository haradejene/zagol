"""Strict Pydantic schemas for Stage-2 LLM structured output (AI_SPEC section 7)."""

from __future__ import annotations

from typing import Any, Final, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.ai.reasons import CATEGORIES, Category, Lang, ReasonCode

SeverityLabel = Literal["none", "low", "medium", "high", "critical"]
Stage2Script = Literal["ethiopic", "latin", "mixed", "none"]


class Stage2CategoryOut(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    label: Category
    confidence: float = Field(ge=0.0, le=1.0)


class Stage2SpanOut(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    start: int
    end: int
    reason_code: str


class Stage2LanguageOut(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    script: Stage2Script
    lang: Lang


class Stage2DangerOut(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    self_harm: bool
    imminent_violence: bool


class Stage2RawOutput(BaseModel):
    """Strict Stage-2 response schema.

    `reason_codes` and `spans[].reason_code` accept strings so `stage2.py` can drop and count
    unknown codes rather than rejecting the whole payload when a model emits an unexpected code.
    """

    model_config = ConfigDict(strict=True, extra="forbid")

    categories: list[Stage2CategoryOut]
    severity: SeverityLabel
    reason_codes: list[str]
    spans: list[Stage2SpanOut]
    language: Stage2LanguageOut
    is_quote_or_report: bool
    danger: Stage2DangerOut
    uncertain: bool


_REASON_ENUM: Final[list[str]] = [str(r) for r in ReasonCode]

STAGE2_JSON_SCHEMA: Final[dict[str, Any]] = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "categories",
        "severity",
        "reason_codes",
        "spans",
        "language",
        "is_quote_or_report",
        "danger",
        "uncertain",
    ],
    "properties": {
        "categories": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["label", "confidence"],
                "properties": {
                    "label": {"type": "string", "enum": list(CATEGORIES)},
                    "confidence": {"type": "number"},
                },
            },
        },
        "severity": {
            "type": "string",
            "enum": ["none", "low", "medium", "high", "critical"],
        },
        "reason_codes": {
            "type": "array",
            "items": {"type": "string", "enum": _REASON_ENUM},
        },
        "spans": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["start", "end", "reason_code"],
                "properties": {
                    "start": {"type": "integer"},
                    "end": {"type": "integer"},
                    "reason_code": {"type": "string", "enum": _REASON_ENUM},
                },
            },
        },
        "language": {
            "type": "object",
            "additionalProperties": False,
            "required": ["script", "lang"],
            "properties": {
                "script": {"type": "string", "enum": ["ethiopic", "latin", "mixed", "none"]},
                "lang": {"type": "string", "enum": ["am", "am-Latn", "om", "ti", "en", "unknown"]},
            },
        },
        "is_quote_or_report": {"type": "boolean"},
        "danger": {
            "type": "object",
            "additionalProperties": False,
            "required": ["self_harm", "imminent_violence"],
            "properties": {
                "self_harm": {"type": "boolean"},
                "imminent_violence": {"type": "boolean"},
            },
        },
        "uncertain": {"type": "boolean"},
    },
}

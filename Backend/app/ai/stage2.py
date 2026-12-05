"""Stage-2 LLM classification on redacted text (AI_SPEC section 7).

Per plan 000 §3 C1 and PROGRESS.md S9: no Stage-2 cache is used; plaintext never persists in
caches, Redis, DB, or logs. Prompt-injection defense uses `<message>` delimiters, untrusted-data
framing, delimiter sanitization inside the message, and strict Pydantic output validation.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Final

from app.ai.llm import LLMGateway
from app.ai.reasons import ReasonCode, Severity
from app.ai.redaction import RedactionResult
from app.ai.schemas import STAGE2_JSON_SCHEMA, Stage2RawOutput

PROMPT_PATH: Final = Path(__file__).resolve().parent / "prompts" / "detect_v1.md"
PROMPT_NAME: Final = "detect_v1"

_VALID_REASONS: Final[dict[str, ReasonCode]] = {str(r): r for r in ReasonCode}
_SEVERITY_MAP: Final[dict[str, Severity]] = {
    "none": Severity.NONE,
    "low": Severity.LOW,
    "medium": Severity.MEDIUM,
    "high": Severity.HIGH,
    "critical": Severity.CRITICAL,
}
# Exact same character lengths (9 and 10) so character offsets inside <message> never shift.
_OPEN_TAG_RE = re.compile(r"<message>", re.IGNORECASE)
_CLOSE_TAG_RE = re.compile(r"</message>", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class Stage2Span:
    start: int  # in original text
    end: int
    reason_code: ReasonCode


@dataclass(frozen=True, slots=True)
class Stage2Result:
    categories: dict[str, float]
    severity: Severity
    reason_codes: tuple[ReasonCode, ...]
    spans: tuple[Stage2Span, ...]
    language: str
    script: str
    is_quote_or_report: bool
    self_harm: bool
    imminent_violence: bool
    uncertain: bool
    model: str
    prompt_version: str
    dropped_reason_codes: int = 0


@lru_cache(maxsize=1)
def load_detect_prompt(path: Path = PROMPT_PATH) -> tuple[str, str]:
    text = path.read_text(encoding="utf-8")
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:8]
    return text, f"{PROMPT_NAME}-{digest}"


def sanitize_message_delimiters(text: str) -> str:
    """Prevent `<message>` / `</message>` inside untrusted text from breaking delimiters."""
    out = _OPEN_TAG_RE.sub("[message]", text)
    return _CLOSE_TAG_RE.sub("[/message]", out)


def validate_and_normalize_stage2(
    raw: Stage2RawOutput,
    redaction: RedactionResult,
    *,
    model: str,
    prompt_version: str,
) -> Stage2Result:
    """Drop unknown reason codes (counting them), deduplicate categories, clip and map spans."""
    # 1. Deduplicate categories (keep highest confidence per label)
    cats: dict[str, float] = {}
    for item in raw.categories:
        prev = cats.get(item.label, 0.0)
        if item.confidence > prev:
            cats[item.label] = round(float(item.confidence), 4)

    # 2. Drop unknown reason codes and count them; preserve order
    dropped = 0
    codes: list[ReasonCode] = []
    seen_codes: set[ReasonCode] = set()
    for code_str in raw.reason_codes:
        rc = _VALID_REASONS.get(code_str)
        if rc is None:
            dropped += 1
            continue
        if rc not in seen_codes:
            seen_codes.add(rc)
            codes.append(rc)

    # 3. Clip spans to redacted length, drop unknown codes & empty spans, map to original.
    n_red = len(redaction.redacted)
    spans: list[Stage2Span] = []
    seen_spans: set[tuple[int, int, ReasonCode]] = set()
    for sp in raw.spans:
        rc = _VALID_REASONS.get(sp.reason_code)
        if rc is None:
            dropped += 1
            continue
        s_red = max(0, min(sp.start, n_red))
        e_red = max(0, min(sp.end, n_red))
        if s_red >= e_red:
            continue
        s_orig, e_orig = redaction.to_original(s_red, e_red)
        if s_orig >= e_orig:
            continue
        key = (s_orig, e_orig, rc)
        if key not in seen_spans:
            seen_spans.add(key)
            spans.append(Stage2Span(s_orig, e_orig, rc))

    return Stage2Result(
        categories=cats,
        severity=_SEVERITY_MAP[raw.severity],
        reason_codes=tuple(codes),
        spans=tuple(spans),
        language=raw.language.lang,
        script=raw.language.script,
        is_quote_or_report=raw.is_quote_or_report,
        self_harm=raw.danger.self_harm,
        imminent_violence=raw.danger.imminent_violence,
        uncertain=raw.uncertain,
        model=model,
        prompt_version=prompt_version,
        dropped_reason_codes=dropped,
    )


async def run_stage2(
    gateway: LLMGateway,
    redaction: RedactionResult,
    *,
    timeout_s: float | None = None,
) -> Stage2Result:
    """Classify redacted text with Stage-2 LLM and return validated `Stage2Result`."""
    system_prompt, prompt_version = load_detect_prompt()
    safe_msg = sanitize_message_delimiters(redaction.redacted)
    user_prompt = f"<message>\n{safe_msg}\n</message>"
    raw_out, model = await gateway.call_json(
        system=system_prompt,
        user=user_prompt,
        schema=STAGE2_JSON_SCHEMA,
        validator=Stage2RawOutput.model_validate,
        tier="fast",
        timeout_s=timeout_s,
    )
    return validate_and_normalize_stage2(
        raw_out, redaction, model=model, prompt_version=prompt_version
    )

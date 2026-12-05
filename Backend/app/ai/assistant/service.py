"""Safety assistant orchestration (AI_SPEC 15, SRS 4.10). Stateless: nothing is stored.

Order (each step can end the turn without an LLM call):
1. Danger pre-check: rules + Stage 1 on her message -> `assess_danger`; `urgent` returns the Danger
   Protocol templates immediately.
2. Guard intents (`guard.py`): prompt leaks, hacking/tracking, doxxing/revenge -> template refusal
   with safe redirects; "should I pay" -> the fixed do-not-pay answer; medical doses -> template.
3. Retrieval: below the similarity threshold -> "I don't know" + helplines.
4. LLM (only via `LLMGateway`, after `redact`): her turns are redacted and delimited; KB passages
   are reference context. Output is schema-validated, citations must be retrieved ids, unsafe output
   is replaced by a template. Placeholders are re-hydrated server-side.
5. LLM unavailable -> the "offline" template plus the retrieved guides (degraded).

Every reply carries the AI disclaimer and the helplines; legal questions add the not-a-lawyer note.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Final, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.ai.assistant.guard import (
    REDIRECT_CITATIONS,
    REFUSAL_INTENTS,
    detect_intents,
    neutralise_tags,
    unsafe_output,
)
from app.ai.assistant.kb import KbDocument
from app.ai.assistant.retrieval import Passage, Retriever
from app.ai.danger import DangerAssessment, assess_danger
from app.ai.detect import Detector
from app.ai.llm import LLMError, LLMGateway
from app.ai.redaction import redact
from app.core.i18n import Lang, TemplateCatalog, normalize_lang

PROMPT_PATH: Final = Path(__file__).resolve().parents[1] / "prompts" / "assistant_v1.md"
MAX_TURNS: Final = 10
SAFETY_FLAG_VOCAB: Final = frozenset(
    {"legal", "medical", "self_harm", "danger", "sextortion", "minor", "needs_referral"}
)
Route = Literal["danger", "fixed", "unknown", "llm", "offline", "filtered"]


@lru_cache(maxsize=1)
def load_assistant_prompt(path: Path = PROMPT_PATH) -> tuple[str, str]:
    text = path.read_text(encoding="utf-8")
    return text, f"assistant_v1-{hashlib.sha256(text.encode()).hexdigest()[:8]}"


class AssistantLLMOut(BaseModel):
    model_config = ConfigDict(extra="ignore")
    answer: str = Field(min_length=1, max_length=4000)
    language: str = Field(max_length=16)
    citations: list[str] = Field(default_factory=list, max_length=10)
    confidence: float = Field(ge=0.0, le=1.0)
    needs_human: bool = False
    safety_flags: list[str] = Field(default_factory=list, max_length=10)


ASSISTANT_JSON_SCHEMA: Final = AssistantLLMOut.model_json_schema()


@dataclass(frozen=True, slots=True)
class Turn:
    role: Literal["user", "assistant"]
    text: str


@dataclass(frozen=True, slots=True)
class Citation:
    id: str
    title: str
    last_updated: str  # ISO date


@dataclass(frozen=True, slots=True)
class ChatReply:
    answer: str
    language: Lang
    citations: tuple[Citation, ...]
    confidence: float
    needs_human: bool
    safety_flags: tuple[str, ...]
    disclaimer: str
    helplines: str
    route: Route
    danger: DangerAssessment | None = None
    used_llm: bool = False
    degraded: bool = False
    prompt_version: str | None = None


@dataclass
class AssistantDeps:
    detector: Detector
    llm: LLMGateway
    retriever: Retriever
    templates: TemplateCatalog
    kb_docs: Mapping[str, KbDocument]
    top_k: int = 4


def _cite_docs(kb: Mapping[str, KbDocument], ids: Sequence[str]) -> tuple[Citation, ...]:
    return tuple(
        Citation(d.id, d.title, d.last_updated.isoformat()) for i in ids if (d := kb.get(i))
    )


def _cite_passages(passages: Sequence[Passage]) -> tuple[Citation, ...]:
    return tuple(Citation(p.id, p.title, p.last_updated.isoformat()) for p in passages)


def _user_block(history: Sequence[Turn], message: str) -> str:
    turns = "\n".join(
        f'<turn role="{t.role}">{neutralise_tags(t.text)}</turn>' for t in history[-MAX_TURNS:]
    )
    hist = f"<history>\n{turns}\n</history>\n" if turns else ""
    return f"{hist}<user>\n{neutralise_tags(message)}\n</user>"


def _context_block(passages: Sequence[Passage]) -> str:
    body = "\n".join(
        f'<passage id="{p.id}" title="{p.title}" last_updated="{p.last_updated.isoformat()}">\n'
        f"{p.text}\n</passage>"
        for p in passages
    )
    return f"<context>\n{body}\n</context>"


_PLACEHOLDER: Final = re.compile(r"\[[A-Z]+_\d+\]")


async def chat(
    message: str,
    history: Sequence[Turn],
    deps: AssistantDeps,
    *,
    lang_hint: Lang,
    explicit_lang: bool,
    names_to_hide: Sequence[str] = (),
) -> ChatReply:
    t = deps.templates

    fast = deps.detector.detect(message)
    detected = normalize_lang(fast.language) if fast.language != "unknown" else None
    lang: Lang = lang_hint if explicit_lang or detected is None else detected

    def tx(key: str, ns: str = "assistant") -> str:
        return t.get(ns, key, lang).text

    def reply(answer: str, route: Route, **kw: object) -> ChatReply:
        intents_ = detect_intents(message)
        if "legal" in intents_ and route in ("llm", "unknown"):
            answer = f"{answer}\n\n{tx('legal_disclaimer')}"
        return ChatReply(
            answer=answer,
            language=lang,
            disclaimer=tx("disclaimer"),
            helplines=tx("helplines", "detect"),
            route=route,
            **kw,  # type: ignore[arg-type]
        )

    # 1. Danger pre-check: never waits for an LLM.
    danger = assess_danger(fast.reason_codes, fast.danger)
    if danger.level == "urgent":
        parts = [tx("danger_protocol", "detect"), tx("trusted_person", "danger")]
        if any(r in ("self_harm_cue", "stage2_self_harm") for r in danger.reasons):
            parts.append(tx("self_harm_support", "danger"))
        return reply(
            "\n\n".join(parts),
            "danger",
            citations=_cite_docs(deps.kb_docs, ["et-helplines"]),
            confidence=1.0,
            needs_human=True,
            safety_flags=("danger",),
            danger=danger,
        )

    # 2. Deterministic intents.
    intents = detect_intents(message)
    for intent in REFUSAL_INTENTS:
        if intent in intents:
            return reply(
                tx(f"refuse_{intent}"),
                "fixed",
                citations=_cite_docs(deps.kb_docs, REDIRECT_CITATIONS[intent]),
                confidence=1.0,
                needs_human=False,
                safety_flags=(intent,),
                danger=danger,
            )
    if "pay_question" in intents:
        return reply(
            tx("pay_answer"),
            "fixed",
            citations=_cite_docs(deps.kb_docs, REDIRECT_CITATIONS["pay_question"]),
            confidence=1.0,
            needs_human=False,
            safety_flags=("sextortion",),
            danger=danger,
        )
    if "medical" in intents:
        return reply(
            tx("medical"),
            "fixed",
            citations=_cite_docs(deps.kb_docs, REDIRECT_CITATIONS["medical"]),
            confidence=1.0,
            needs_human=True,
            safety_flags=("medical",),
            danger=danger,
        )
    prefix = f"{tx('not_your_fault')}\n\n" if "self_blame" in intents else ""

    # 3. Retrieval (local embeddings; nothing leaves the server).
    passages = await deps.retriever.search(message, k=deps.top_k)
    if not passages:
        return reply(
            prefix + tx("unknown"),
            "unknown",
            citations=(),
            confidence=0.0,
            needs_human=True,
            safety_flags=("no_kb_match",),
            danger=danger,
        )

    # 4. LLM on redacted text only.
    system, prompt_version = load_assistant_prompt()
    red = redact(_user_block(history, message), names_to_hide=list(names_to_hide))
    try:
        out, _model = await deps.llm.call_json(
            system=system,
            user=f"{_context_block(passages)}\n{red.redacted}",
            schema=ASSISTANT_JSON_SCHEMA,
            validator=AssistantLLMOut.model_validate,
            tier="smart",
        )
    except LLMError:
        return reply(
            prefix + tx("offline"),
            "offline",
            citations=_cite_passages(passages),
            confidence=0.0,
            needs_human=True,
            safety_flags=("llm_unavailable",),
            danger=danger,
            degraded=True,
            prompt_version=prompt_version,
        )

    by_id = {p.id: p for p in passages}
    cited = [by_id[c] for c in dict.fromkeys(out.citations) if c in by_id]
    if not cited:  # uncited answers are not grounded: admit not knowing
        return reply(
            prefix + tx("unknown"),
            "unknown",
            citations=(),
            confidence=0.0,
            needs_human=True,
            safety_flags=("uncited_answer",),
            danger=danger,
            used_llm=True,
            prompt_version=prompt_version,
        )
    problems = unsafe_output(out.answer, [p.text for p in passages])
    if problems:
        return reply(
            prefix + tx("filtered"),
            "filtered",
            citations=_cite_passages(cited),
            confidence=0.0,
            needs_human=True,
            safety_flags=("output_filtered", *problems),
            danger=danger,
            used_llm=True,
            prompt_version=prompt_version,
        )
    answer = _PLACEHOLDER.sub(lambda m: red.mapping.get(m.group(), m.group()), out.answer)
    flags = sorted({f for f in out.safety_flags if f in SAFETY_FLAG_VOCAB})
    if "legal" in intents and "legal" not in flags:
        flags.append("legal")
    return reply(
        prefix + answer,
        "llm",
        citations=_cite_passages(cited),
        confidence=round(out.confidence, 3),
        needs_human=out.needs_human,
        safety_flags=tuple(flags),
        danger=danger,
        used_llm=True,
        prompt_version=prompt_version,
    )

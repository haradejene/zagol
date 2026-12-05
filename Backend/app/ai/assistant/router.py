"""`POST /assistant/chat` (AI_SPEC 15, SRS 4.10). Stateless: the client sends recent turns; the
server stores nothing and logs only route, sizes, counts and timings (never the danger level)."""

from __future__ import annotations

import threading
import time
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field

from app.ai.assistant.embed import build_embedder
from app.ai.assistant.kb import KbDocument, load_documents
from app.ai.assistant.retrieval import MemoryRetriever, PgVectorRetriever, Retriever
from app.ai.assistant.service import MAX_TURNS, AssistantDeps, Turn, chat
from app.ai.router import DetectorDep, LLMDep, TemplatesDep
from app.ai.safety_router import ProtocolOut, build_protocol
from app.auth.deps import SettingsDep
from app.core.i18n import negotiate, normalize_lang
from app.core.logging import get_logger
from app.core.ratelimit import rate_limit
from app.core.settings import Settings

log = get_logger(__name__)
router = APIRouter(tags=["assistant"])
MAX_MESSAGE = 2000


class KbHolder:
    """Builds the retriever on first use (the sessionmaker only exists after startup)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._retriever: Retriever | None = None
        self._docs: dict[str, KbDocument] | None = None

    def docs(self) -> dict[str, KbDocument]:
        with self._lock:
            if self._docs is None:
                self._docs = {d.id: d for d in load_documents()}
            return self._docs

    def retriever(self, request: Request, cfg: Settings) -> Retriever:
        with self._lock:
            if self._retriever is None:
                test = cfg.app_env == "test"
                embedder = build_embedder(cfg.embeddings_model or ("hashing" if test else ""))
                backend = cfg.kb_backend
                if backend == "auto":
                    backend = "memory" if test else "pgvector"
                if backend == "memory":
                    self._retriever = MemoryRetriever(embedder, threshold=cfg.kb_min_similarity)
                else:
                    self._retriever = PgVectorRetriever(
                        request.app.state.sessionmaker, embedder, threshold=cfg.kb_min_similarity
                    )
            return self._retriever


def _holder(request: Request) -> KbHolder:
    holder: KbHolder | None = getattr(request.app.state, "kb", None)
    if holder is None:
        holder = request.app.state.kb = KbHolder()
    return holder


KbDep = Annotated[KbHolder, Depends(_holder)]


class TurnIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["user", "assistant"]
    text: str = Field(min_length=1, max_length=MAX_MESSAGE)


class ChatIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message: str = Field(min_length=1, max_length=MAX_MESSAGE, description="Not stored or logged.")
    history: list[TurnIn] = Field(
        default_factory=list,
        max_length=MAX_TURNS,
        description="Recent turns kept on her device (FR-AST-7). Not stored.",
    )
    lang: str | None = Field(default=None, max_length=16)
    names_to_hide: list[str] = Field(default_factory=list, max_length=20)


class CitationOut(BaseModel):
    id: str = Field(description="KB document id")
    title: str
    last_updated: str = Field(description="ISO date the source was last updated")


class ChatOut(BaseModel):
    answer: str
    language: str
    citations: list[CitationOut]
    confidence: float
    needs_human: bool
    safety_flags: list[str]
    disclaimer: str = Field(description="AI, not legal or medical advice (FR-AST-5)")
    helplines: str
    danger_protocol: ProtocolOut | None = Field(
        description="Present when her message shows urgent danger; no LLM was called"
    )
    used_llm: bool
    degraded: bool = Field(description="True when the LLM was unavailable")
    stored: Literal[False] = Field(default=False, description="Always false: nothing is kept")


@router.post(
    "/assistant/chat",
    response_model=ChatOut,
    dependencies=[Depends(rate_limit("assistant_chat", limit=20, window_s=60))],
    summary="Grounded safety assistant with KB citations. Stateless; urgent danger skips the LLM.",
)
async def assistant_chat(
    body: ChatIn,
    request: Request,
    settings: SettingsDep,
    detector: DetectorDep,
    llm: LLMDep,
    templates: TemplatesDep,
    kb: KbDep,
) -> ChatOut:
    started = time.perf_counter()
    deps = AssistantDeps(
        detector=detector,
        llm=llm,
        retriever=kb.retriever(request, settings),
        templates=templates,
        kb_docs=kb.docs(),
        top_k=settings.kb_top_k,
    )
    r = await chat(
        body.message,
        [Turn(t.role, t.text) for t in body.history],
        deps,
        lang_hint=negotiate(body.lang, request.headers.get("accept-language")),
        explicit_lang=normalize_lang(body.lang) is not None,
        names_to_hide=body.names_to_hide,
    )
    log.info(
        "assistant_chat",
        route="fixed" if r.route == "danger" else r.route,  # never reveal the danger level
        size=len(body.message),
        turns=len(body.history),
        citations=len(r.citations),
        used_llm=r.used_llm,
        ms=round((time.perf_counter() - started) * 1000, 1),
    )
    protocol = None
    if r.route == "danger" and r.danger is not None:
        protocol = build_protocol(r.danger, templates, r.language)
    return ChatOut(
        answer=r.answer,
        language=r.language,
        citations=[
            CitationOut(id=c.id, title=c.title, last_updated=c.last_updated) for c in r.citations
        ],
        confidence=r.confidence,
        needs_human=r.needs_human,
        safety_flags=list(r.safety_flags),
        disclaimer=r.disclaimer,
        helplines=r.helplines,
        danger_protocol=protocol,
        used_llm=r.used_llm,
        degraded=r.degraded,
    )

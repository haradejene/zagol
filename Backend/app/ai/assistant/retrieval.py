"""KB retrieval with a similarity threshold (AI_SPEC 15).

`MemoryRetriever` indexes `data/kb` in process (tests, dev without a DB); `PgVectorRetriever`
queries `kb_chunks` (HNSW, cosine) filled by `scripts/ingest_kb.py`. Both return passages above the
threshold, best first, at most one passage per document.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Protocol

import anyio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.ai.assistant.embed import Embedder, cosine
from app.ai.assistant.kb import KbChunk, KbDocument, chunk_all, load_documents
from app.db.models.kb import KbChunk as KbChunkRow
from app.db.models.kb import KbDocument as KbDocumentRow


@dataclass(frozen=True, slots=True)
class Passage:
    id: str  # KB document id (what the assistant cites)
    title: str
    last_updated: date
    text: str
    similarity: float


class Retriever(Protocol):
    threshold: float

    async def search(self, query: str, *, k: int) -> list[Passage]: ...


def _best_per_doc(scored: Sequence[Passage], k: int, threshold: float) -> list[Passage]:
    out: list[Passage] = []
    seen: set[str] = set()
    for p in sorted(scored, key=lambda p: -p.similarity):
        if p.similarity < threshold or p.id in seen:
            continue
        seen.add(p.id)
        out.append(p)
        if len(out) == k:
            break
    return out


class MemoryRetriever:
    def __init__(
        self,
        embedder: Embedder,
        docs: Sequence[KbDocument] | None = None,
        *,
        threshold: float | None = None,
    ) -> None:
        self.embedder = embedder
        self.threshold = embedder.default_threshold if threshold is None else threshold
        self.docs = {d.id: d for d in (load_documents() if docs is None else docs)}
        self.chunks: list[KbChunk] = chunk_all(self.docs.values())
        self._vectors: list[list[float]] | None = None  # embedded on first search

    async def search(self, query: str, *, k: int) -> list[Passage]:
        if self._vectors is None:
            self._vectors = self.embedder.embed([c.text for c in self.chunks])
        q = self.embedder.embed([query])[0]
        scored = []
        for c, v in zip(self.chunks, self._vectors, strict=True):
            d = self.docs[c.doc_id]
            scored.append(Passage(d.id, d.title, d.last_updated, c.text, cosine(q, v)))
        return _best_per_doc(scored, k, self.threshold)


class PgVectorRetriever:
    def __init__(
        self,
        sessionmaker: async_sessionmaker[AsyncSession],
        embedder: Embedder,
        *,
        threshold: float | None = None,
    ) -> None:
        self.sessionmaker = sessionmaker
        self.embedder = embedder
        self.threshold = embedder.default_threshold if threshold is None else threshold

    async def search(self, query: str, *, k: int) -> list[Passage]:
        q = (await anyio.to_thread.run_sync(self.embedder.embed, [query]))[0]
        dist = KbChunkRow.embedding.cosine_distance(q)
        stmt = (
            select(KbChunkRow.doc_id, KbChunkRow.text, KbDocumentRow.title,
                   KbDocumentRow.last_updated, dist.label("dist"))
            .join(KbDocumentRow, KbDocumentRow.id == KbChunkRow.doc_id)
            .where(KbChunkRow.embed_model == self.embedder.name)
            .order_by(dist)
            .limit(k * 4)
        )  # fmt: skip
        async with self.sessionmaker() as s:
            rows = (await s.execute(stmt)).all()
        scored = [Passage(r[0], r[2], r[3], r[1], 1.0 - float(r[4])) for r in rows]
        return _best_per_doc(scored, k, self.threshold)

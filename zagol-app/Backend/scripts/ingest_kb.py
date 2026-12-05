"""Ingest the assistant KB (`make kb`): data/kb/*.md -> chunks -> local embeddings -> pgvector.

Idempotent: documents whose sha256 and embedder are unchanged are skipped; changed documents are
re-chunked; documents removed from data/kb are deleted. KB text is curated reference material,
never user content. Uses EMBEDDINGS_MODEL ("" = fastembed multilingual MiniLM, "hashing" = test).

    python -m scripts.ingest_kb [--embedder hashing] [--database-url URL]
"""

from __future__ import annotations

import argparse
import asyncio

from sqlalchemy import delete, func, select

from app.ai.assistant.embed import Embedder, build_embedder
from app.ai.assistant.kb import chunk_document, load_documents
from app.core.ids import new_id
from app.core.settings import get_settings
from app.db.models.kb import KbChunk, KbDocument
from app.db.session import create_engine, make_sessionmaker


async def ingest(database_url: str, embedder: Embedder, *, role: str | None) -> dict[str, int]:
    docs = load_documents()
    engine = create_engine(database_url, role=role)
    stats = {"documents": len(docs), "embedded": 0, "skipped": 0, "removed": 0, "chunks": 0}
    try:
        async with make_sessionmaker(engine)() as s:
            for d in docs:
                row = await s.get(KbDocument, d.id)
                have = await s.scalar(
                    select(func.count())
                    .select_from(KbChunk)
                    .where(KbChunk.doc_id == d.id, KbChunk.embed_model == embedder.name)
                )
                if row is not None and row.sha256 == d.sha256 and have:
                    stats["skipped"] += 1
                    continue
                if row is None:
                    row = KbDocument(id=d.id)
                    s.add(row)
                row.title, row.language, row.source = d.title, d.language, d.source
                row.last_updated, row.audience = d.last_updated, d.audience
                row.verified_by, row.needs_native_review = d.verified_by, d.needs_native_review
                row.sha256 = d.sha256
                await s.flush()
                await s.execute(delete(KbChunk).where(KbChunk.doc_id == d.id))
                chunks = chunk_document(d)
                vectors = embedder.embed([c.text for c in chunks])
                for c, v in zip(chunks, vectors, strict=True):
                    s.add(
                        KbChunk(
                            id=new_id(),
                            doc_id=d.id,
                            ord=c.ord,
                            text=c.text,
                            embed_model=embedder.name,
                            embedding=v,
                        )
                    )
                stats["embedded"] += 1
                stats["chunks"] += len(chunks)
            keep = [d.id for d in docs]
            res = await s.execute(delete(KbDocument).where(KbDocument.id.not_in(keep)))
            stats["removed"] = int(getattr(res, "rowcount", 0) or 0)
            await s.commit()
    finally:
        await engine.dispose()
    return stats


def main() -> None:
    cfg = get_settings()
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--embedder", default=cfg.embeddings_model)
    ap.add_argument("--database-url", default=cfg.database_url)
    args = ap.parse_args()
    stats = asyncio.run(
        ingest(args.database_url, build_embedder(args.embedder), role=cfg.db_role or None)
    )
    print(" ".join(f"{k}={v}" for k, v in stats.items()))


if __name__ == "__main__":
    main()

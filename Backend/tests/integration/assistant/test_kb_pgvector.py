"""S14 integration: ingest data/kb into pgvector, retrieve with the HNSW cosine index."""

from __future__ import annotations

import pytest
from sqlalchemy import func, select

from app.ai.assistant.embed import HashingEmbedder
from app.ai.assistant.retrieval import PgVectorRetriever
from app.db.models.kb import KbChunk
from app.db.session import create_engine, make_sessionmaker
from scripts.ingest_kb import ingest

pytestmark = pytest.mark.integration


async def test_ingest_is_idempotent_and_pgvector_retrieval_works(db_url: str) -> None:
    emb = HashingEmbedder()
    first = await ingest(db_url, emb, role="zagol_app")
    assert first["embedded"] == first["documents"] >= 7
    assert first["chunks"] >= 7
    again = await ingest(db_url, emb, role="zagol_app")
    assert again["skipped"] == again["documents"]
    assert again["embedded"] == 0

    engine = create_engine(db_url, role="zagol_app")
    try:
        sm = make_sessionmaker(engine)
        async with sm() as s:
            n = await s.scalar(select(func.count()).select_from(KbChunk))
            assert n == first["chunks"]
        r = PgVectorRetriever(sm, emb)
        hits = await r.search("how do I keep screenshots as evidence", k=3)
        assert hits[0].id == "evidence-capture"
        assert hits[0].similarity >= r.threshold
        assert await r.search("best recipe for injera", k=3) == []
    finally:
        await engine.dispose()

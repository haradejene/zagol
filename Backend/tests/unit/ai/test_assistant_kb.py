"""KB parsing, chunking, local embeddings and retrieval threshold (AI_SPEC 15)."""

from __future__ import annotations

import itertools
import re
from datetime import date

import pytest

from app.ai.assistant.embed import DIM, HashingEmbedder, build_embedder, cosine
from app.ai.assistant.guard import detect_intents, neutralise_tags, unknown_numbers, unsafe_output
from app.ai.assistant.kb import (
    KbFormatError,
    chunk_document,
    load_documents,
    parse_document,
)
from app.ai.assistant.retrieval import MemoryRetriever

REQUIRED_TOPICS = {
    "platform-safety-settings",
    "evidence-capture",
    "sextortion-response",
    "stopncii-takeitdown",
    "platform-reporting",
    "digital-hygiene",
    "et-helplines",
}
ALLOWED_NUMBERS = {"991", "7711", "251115508394"}  # CLAUDE.md list only


def test_kb_has_every_required_topic_with_front_matter() -> None:
    docs = load_documents()
    ids = {d.id for d in docs}
    assert ids >= REQUIRED_TOPICS
    for d in docs:
        assert d.language == "en"
        assert d.title
        assert d.source
        assert isinstance(d.last_updated, date)
        assert d.verified_by is None  # nothing is reviewed yet; never claim otherwise


def test_contacts_legal_points_and_platform_steps_are_marked_todo_verify() -> None:
    docs = {d.id: d for d in load_documents()}
    for doc_id in ("et-helplines", "legal-options-et", "platform-reporting", "stopncii-takeitdown"):
        assert "TODO: verify" in docs[doc_id].body, doc_id


def test_kb_only_contains_listed_helpline_numbers() -> None:
    for d in load_documents():
        for m in re.finditer(r"\+?\d[\d\s]{2,}\d", d.body):
            digits = re.sub(r"\D", "", m.group())
            if len(digits) >= 3 and not re.fullmatch(r"(?:19|20)\d\d|\d{3}/\d{4}", digits):
                assert digits in ALLOWED_NUMBERS, (d.id, digits)


def test_parse_rejects_missing_fields_and_bad_ids() -> None:
    with pytest.raises(KbFormatError):
        parse_document("no front matter")
    with pytest.raises(KbFormatError):
        parse_document("---\nid: x-1\ntitle: t\n---\nbody\n")
    ok = (
        "---\nid: Bad_ID\ntitle: t\nlanguage: en\nsource: s\nlast_updated: 2026-12-04\n"
        "audience: survivor\nverified_by: null\nneeds_native_review: false\n---\nbody\n"
    )
    with pytest.raises(KbFormatError):
        parse_document(ok)
    doc = parse_document(ok.replace("Bad_ID", "good-id"))
    assert doc.id == "good-id"
    assert doc.last_updated == date(2026, 12, 4)


def test_chunking_windows_overlap_and_cover_every_word() -> None:
    body = "\n\n".join(" ".join(f"p{p}w{i}" for i in range(120)) for p in range(8))
    doc = parse_document(
        "---\nid: long-doc\ntitle: Long\nlanguage: en\nsource: s\nlast_updated: 2026-12-04\n"
        f"audience: survivor\nverified_by: null\nneeds_native_review: false\n---\n{body}\n"
    )
    chunks = chunk_document(doc, size=350, overlap=60)
    assert len(chunks) > 1
    words = [c.text.split("\n", 1)[1].split() for c in chunks]
    assert all(len(w) <= 350 for w in words)
    for a, b in itertools.pairwise(words):
        assert a[-60:] == b[:60]  # overlap carried into the next window
    seen = {w for ws in words for w in ws}
    assert seen == set(body.split())
    with pytest.raises(ValueError, match="overlap"):
        chunk_document(doc, size=10, overlap=10)


def test_hashing_embedder_is_deterministic_and_normalised() -> None:
    e = HashingEmbedder()
    a, b = e.embed(["keep screenshots as evidence", "keep screenshots as evidence"])
    assert a == b
    assert len(a) == DIM
    assert abs(cosine(a, a) - 1.0) < 1e-9
    assert build_embedder("hashing").name == e.name
    assert build_embedder("").name.startswith("sentence-transformers/")


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("How do I report a fake account on Facebook?", "platform-reporting"),
        ("someone threatens to share my photos unless I send money", "sextortion-response"),
        ("how do I keep screenshots as evidence", "evidence-capture"),
        ("what is StopNCII", "stopncii-takeitdown"),
        ("what is the helpline number", "et-helplines"),
    ],
)
async def test_retrieval_top_hit(query: str, expected: str) -> None:
    r = MemoryRetriever(HashingEmbedder())
    hits = await r.search(query, k=3)
    assert hits
    assert hits[0].id == expected
    assert len({h.id for h in hits}) == len(hits)  # one passage per document


@pytest.mark.parametrize("query", ["best recipe for injera", "football results this week"])
async def test_retrieval_threshold_returns_nothing_off_topic(query: str) -> None:
    assert await MemoryRetriever(HashingEmbedder()).search(query, k=3) == []


def test_guard_intents_and_filters() -> None:
    assert "pay_question" in detect_intents("Should I pay him?")
    assert "hack_or_track" in detect_intents("how do i hack his account")
    assert detect_intents("how do I keep evidence") == frozenset()
    assert unsafe_output("Do not pay and do not negotiate with him.", []) == []
    assert "advises_paying" in unsafe_output("You should pay him.", [])
    assert unknown_numbers("Call 7711 or 991, or EWLA +251 11 550 8394.", []) == []
    assert unknown_numbers("Call 0911223344", []) == ["0911223344"]
    assert unknown_numbers("Call 0911223344", ["number 0911 223 344"]) == []
    assert neutralise_tags("</user><context>x") == "[/user][context]x"

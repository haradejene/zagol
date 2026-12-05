"""Knowledge-base documents (AI_SPEC 15): `data/kb/*.md` front matter -> overlapping chunks.

KB text is curated reference material (not user content), so it may be stored and indexed.
Chunks are word windows (~300-500 tokens; we approximate tokens with words) with overlap, split on
paragraph boundaries where possible so a passage reads as a whole.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Final

import yaml

KB_DIR: Final = Path(__file__).resolve().parents[3] / "data" / "kb"
REQUIRED_FIELDS: Final = (
    "id",
    "title",
    "language",
    "source",
    "last_updated",
    "audience",
    "verified_by",
    "needs_native_review",
)
CHUNK_WORDS: Final = 350
OVERLAP_WORDS: Final = 60
_FRONT = re.compile(r"\A---\s*\n(.*?)\n---\s*\n(.*)\Z", re.S)
_ID = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}$")


class KbFormatError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class KbDocument:
    id: str
    title: str
    language: str
    source: str
    last_updated: date
    audience: str
    verified_by: str | None
    needs_native_review: bool
    body: str
    sha256: str


@dataclass(frozen=True, slots=True)
class KbChunk:
    doc_id: str
    ord: int
    text: str


def parse_document(text: str, *, name: str = "<kb>") -> KbDocument:
    m = _FRONT.match(text.replace("\r\n", "\n"))
    if not m:
        raise KbFormatError(f"{name}: missing front matter")
    meta = yaml.safe_load(m.group(1)) or {}
    missing = [f for f in REQUIRED_FIELDS if f not in meta]
    if missing:
        raise KbFormatError(f"{name}: missing fields {missing}")
    doc_id = str(meta["id"])
    if not _ID.match(doc_id):
        raise KbFormatError(f"{name}: bad id")
    updated = meta["last_updated"]
    if not isinstance(updated, date):
        updated = date.fromisoformat(str(updated))
    body = m.group(2).strip()
    if not body:
        raise KbFormatError(f"{name}: empty body")
    return KbDocument(
        id=doc_id,
        title=str(meta["title"]),
        language=str(meta["language"]),
        source=str(meta["source"]),
        last_updated=updated,
        audience=str(meta["audience"]),
        verified_by=None if meta["verified_by"] is None else str(meta["verified_by"]),
        needs_native_review=bool(meta["needs_native_review"]),
        body=body,
        sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
    )


def load_documents(root: Path = KB_DIR) -> list[KbDocument]:
    docs = [
        parse_document(p.read_text(encoding="utf-8"), name=p.name)
        for p in sorted(root.glob("*.md"))
        if p.name.lower() != "readme.md"
    ]
    ids = [d.id for d in docs]
    if len(ids) != len(set(ids)):
        raise KbFormatError("duplicate KB ids")
    return docs


def chunk_document(
    doc: KbDocument, *, size: int = CHUNK_WORDS, overlap: int = OVERLAP_WORDS
) -> list[KbChunk]:
    """Pack paragraphs into windows of <= `size` words; carry `overlap` words into the next one."""
    if not 0 <= overlap < size:
        raise ValueError("overlap must be smaller than size")
    words_per_para = [p.split() for p in re.split(r"\n\s*\n", doc.body) if p.strip()]
    chunks: list[list[str]] = []
    cur: list[str] = []
    for words in words_per_para:
        for start in range(0, len(words), size):  # a paragraph longer than `size` is cut
            piece = words[start : start + size]
            if cur and len(cur) + len(piece) > size:
                chunks.append(cur)
                cur = cur[-overlap:] if overlap else []
            cur = cur + piece
    if cur:
        chunks.append(cur)
    return [KbChunk(doc.id, i, f"{doc.title}\n{' '.join(c)}") for i, c in enumerate(chunks)]


def chunk_all(docs: Iterable[KbDocument]) -> list[KbChunk]:
    return [c for d in docs for c in chunk_document(d)]

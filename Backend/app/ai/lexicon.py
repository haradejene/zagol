"""Lexicon loading and validation (AI_SPEC section 4). Rules are data in data/lexicon/*.yaml.

Policy:
- `approved` entries load everywhere; `proposed` entries load only outside prod and set
  `Lexicon.unreviewed` so the UI can show its warning banner.
- Non-English entries must carry `gloss_en` and keep `needs_native_review: true` until a named
  `reviewer` approves them. Nothing local-language is invented here; files ship empty.
- `signal` entries (currency, amount, phone, URL) feed later stages; they need no reason code.
- Phrase and token patterns are normalized at load time so they match `NormalizedText`.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.ai.normalize import normalize
from app.ai.reasons import Category, ReasonCode
from app.core.logging import get_logger

log = get_logger(__name__)

LEXICON_DIR: Final = Path(__file__).resolve().parents[2] / "data" / "lexicon"
FILE_LANG: Final[dict[str, str]] = {
    "common": "*", "eng": "en", "amh": "am", "amh_latn": "am-Latn", "orm": "om", "tir": "ti",
}  # fmt: skip
Signal = Literal["currency", "amount", "phone_et", "url"]


class EntryIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[a-z]{3,8}(-[a-z0-9]+)+$")
    kind: Literal["regex", "phrase", "token"]
    pattern: str = Field(min_length=1, max_length=500)
    categories: list[Category] = Field(default_factory=list)
    reason_code: ReasonCode | None = None
    signal: Signal | None = None
    weight: float = Field(ge=0.0, le=1.0)
    status: Literal["proposed", "approved"] = "proposed"
    needs_native_review: bool = True
    gloss_en: str | None = None
    reviewer: str | None = None

    @field_validator("pattern")
    @classmethod
    def _compiles(cls, v: str) -> str:
        try:
            re.compile(v)  # phrases/tokens are literal but must still be valid text
        except re.error as exc:  # not a ValueError, so pydantic would not wrap it
            raise ValueError(f"invalid regex: {exc}") from exc
        return v

    @model_validator(mode="after")
    def _has_effect(self) -> EntryIn:
        if self.reason_code is None and self.signal is None:
            raise ValueError(f"{self.id}: needs reason_code or signal")
        return self


class FileIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    meta: dict[str, object]
    entries: list[EntryIn] = Field(default_factory=list)


@dataclass(frozen=True, slots=True)
class Entry:
    id: str
    language: str  # "*" for language-independent
    kind: str
    pattern: str
    regex: re.Pattern[str] | None
    phrase: tuple[str, ...]  # normalized tokens for phrase/token kinds
    categories: tuple[str, ...]
    reason_code: ReasonCode | None
    signal: str | None
    weight: float
    approved: bool


@dataclass(frozen=True, slots=True)
class Lexicon:
    entries: tuple[Entry, ...]
    version: str
    unreviewed: bool  # proposed entries are loaded (dev only)

    def for_languages(self, langs: frozenset[str]) -> tuple[Entry, ...]:
        return tuple(e for e in self.entries if e.language == "*" or e.language in langs)


class LexiconError(ValueError):
    pass


def _validate_file(stem: str, data: FileIn) -> None:
    lang = FILE_LANG[stem]
    if data.meta.get("language") != lang:
        raise LexiconError(f"{stem}.yaml: meta.language must be {lang!r}")
    local = lang not in ("en", "*")
    for e in data.entries:
        if not e.id.startswith(f"{stem.replace('_', '')}-"):
            raise LexiconError(f"{e.id}: id must start with {stem.replace('_', '')}-")
        if local and not e.gloss_en:
            raise LexiconError(f"{e.id}: local-language entries need gloss_en")
        if local and e.status == "proposed" and not e.needs_native_review:
            raise LexiconError(f"{e.id}: proposed local entries must keep needs_native_review")
        if e.status == "approved" and local and not e.reviewer:
            raise LexiconError(f"{e.id}: approved local entries need a named reviewer")


def _compile(stem: str, e: EntryIn) -> Entry:
    regex = re.compile(e.pattern) if e.kind == "regex" else None
    phrase = tuple(t.text for t in normalize(e.pattern).tokens) if e.kind != "regex" else ()
    if e.kind == "token" and len(phrase) != 1:
        raise LexiconError(f"{e.id}: token entries must be exactly one token")
    if e.kind != "regex" and not phrase:
        raise LexiconError(f"{e.id}: pattern has no tokens after normalization")
    return Entry(
        id=e.id, language=FILE_LANG[stem], kind=e.kind, pattern=e.pattern, regex=regex,
        phrase=phrase, categories=tuple(e.categories), reason_code=e.reason_code,
        signal=e.signal, weight=e.weight, approved=e.status == "approved",
    )  # fmt: skip


def load_lexicon(root: Path = LEXICON_DIR, *, include_proposed: bool) -> Lexicon:
    entries: list[Entry] = []
    digest = hashlib.sha256()
    seen: set[str] = set()
    unreviewed = False
    for stem in FILE_LANG:
        path = root / f"{stem}.yaml"
        if not path.is_file():
            continue
        raw = path.read_bytes()
        digest.update(stem.encode() + b"\0" + raw)
        data = FileIn.model_validate(yaml.safe_load(raw) or {"meta": {}})
        _validate_file(stem, data)
        for e in data.entries:
            if e.id in seen:
                raise LexiconError(f"duplicate entry id {e.id}")
            seen.add(e.id)
            if e.status == "proposed" and not include_proposed:
                continue
            unreviewed |= e.status == "proposed"
            entries.append(_compile(stem, e))
    if unreviewed:
        log.warning("lexicon_unreviewed_entries_loaded")
    return Lexicon(tuple(entries), digest.hexdigest()[:12], unreviewed)


class LexiconStore:
    """Holds the active lexicon; in dev it reloads when a file changes (hot reload)."""

    def __init__(self, root: Path = LEXICON_DIR, *, app_env: str) -> None:
        self.root = root
        self.include_proposed = app_env != "prod"
        self.hot_reload = app_env == "dev"
        self._stamp = self._mtimes()
        self._lexicon = load_lexicon(root, include_proposed=self.include_proposed)

    def _mtimes(self) -> tuple[float, ...]:
        return tuple(p.stat().st_mtime for p in sorted(self.root.glob("*.yaml")))

    def get(self) -> Lexicon:
        if self.hot_reload:
            stamp = self._mtimes()
            if stamp != self._stamp:
                self._lexicon = load_lexicon(self.root, include_proposed=self.include_proposed)
                self._stamp = stamp
        return self._lexicon

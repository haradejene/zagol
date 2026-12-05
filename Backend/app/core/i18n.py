"""Locale negotiation and the localized template catalog.

Templates: `data/templates/<lang>/<namespace>.yaml`, a mapping of key -> string, or
key -> {text: ..., needs_native_review: bool}. A key missing in the requested language falls back
to English and increments the `template_missing` counter (language, namespace and key only).
"""

from __future__ import annotations

import string
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final, Literal

import yaml

from app.core.logging import get_logger

Lang = Literal["am", "om", "en", "ti"]
SUPPORTED: Final[tuple[Lang, ...]] = ("am", "om", "en", "ti")
DEFAULT_LANG: Final[Lang] = "en"
TEMPLATES_DIR: Final = Path(__file__).resolve().parents[2] / "data" / "templates"

# Primary subtags and ISO 639-2/3 codes we accept for each supported language.
_ALIASES: Final[dict[str, Lang]] = {
    "am": "am", "amh": "am",
    "om": "om", "orm": "om", "gaz": "om",
    "en": "en", "eng": "en",
    "ti": "ti", "tir": "ti",
}  # fmt: skip

log = get_logger(__name__)


def normalize_lang(tag: str | None) -> Lang | None:
    """Map a BCP 47 tag (e.g. `am-Latn-ET`, `om`, `en-GB`) to a supported language."""
    if not tag:
        return None
    primary = tag.strip().replace("_", "-").split("-")[0].lower()
    return _ALIASES.get(primary)


def negotiate(lang_param: str | None = None, accept_language: str | None = None) -> Lang:
    """Pick the response language: explicit `lang` param, then Accept-Language q-order, then en."""
    explicit = normalize_lang(lang_param)
    if explicit:
        return explicit
    candidates: list[tuple[float, int, Lang]] = []
    for idx, part in enumerate((accept_language or "").split(",")[:20]):
        tag, _, params = part.strip().partition(";")
        q = 1.0
        if params.strip().startswith("q="):
            try:
                q = float(params.strip()[2:])
            except ValueError:
                continue
        lang = normalize_lang(tag)
        if lang and q > 0:
            candidates.append((-q, idx, lang))
    return min(candidates)[2] if candidates else DEFAULT_LANG


class TemplateNotFoundError(KeyError):
    """No template in the requested language or in English."""


@dataclass(frozen=True, slots=True)
class Rendered:
    text: str
    lang: Lang
    needs_native_review: bool
    fallback: bool
    audio_id: str | None = None


@dataclass(frozen=True, slots=True)
class _Entry:
    text: str
    needs_native_review: bool
    audio_id: str | None = None


@dataclass
class TemplateCatalog:
    """Loads templates lazily from disk and caches them per instance (no module globals)."""

    root: Path = TEMPLATES_DIR
    missing: Counter[tuple[str, str, str]] = field(default_factory=Counter)
    _cache: dict[tuple[str, str], dict[str, _Entry]] = field(default_factory=dict)

    def _load(self, lang: str, namespace: str) -> dict[str, _Entry]:
        key = (lang, namespace)
        if key not in self._cache:
            path = self.root / lang / f"{namespace}.yaml"
            entries: dict[str, _Entry] = {}
            if path.is_file():
                raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
                for k, v in raw.items():
                    if isinstance(v, dict):
                        audio_raw = v.get("audio_id")
                        entries[str(k)] = _Entry(
                            str(v["text"]),
                            bool(v.get("needs_native_review", lang != "en")),
                            str(audio_raw) if audio_raw else None,
                        )
                    else:
                        entries[str(k)] = _Entry(str(v), lang != "en")
            self._cache[key] = entries
        return self._cache[key]

    def get(self, namespace: str, key: str, lang: Lang, **params: object) -> Rendered:
        """Render a template. Params fill `$name` placeholders (string.Template, safe)."""
        return self._render(namespace, key, lang, params, log_missing=True)

    def get_unlogged(self, namespace: str, key: str, lang: Lang, **params: object) -> Rendered:
        """Like `get`, but a fallback is only counted, not logged: the startup check logs one
        summary per language instead of one line per key."""
        return self._render(namespace, key, lang, params, log_missing=False)

    def _render(
        self,
        namespace: str,
        key: str,
        lang: Lang,
        params: dict[str, object],
        *,
        log_missing: bool,
    ) -> Rendered:
        entry = self._load(lang, namespace).get(key)
        used: Lang = lang
        if entry is None:
            if lang != DEFAULT_LANG:
                self.missing[(lang, namespace, key)] += 1
                if log_missing:
                    log.warning(
                        "template_missing", lang=lang, namespace=namespace, template_key=key
                    )
            entry = self._load(DEFAULT_LANG, namespace).get(key)
            used = DEFAULT_LANG
        if entry is None:
            raise TemplateNotFoundError(f"{namespace}.{key}")
        text = string.Template(entry.text).safe_substitute({k: str(v) for k, v in params.items()})
        return Rendered(
            text, used, entry.needs_native_review, fallback=used != lang, audio_id=entry.audio_id
        )

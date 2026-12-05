"""Reversible in-memory PII redaction before Stage-2 LLM calls (AI_SPEC section 6).

Replaces phones, emails, URLs, @handles, long digit runs (IDs/accounts), names (user-supplied
`names_to_hide` plus a conservative capitalized-token heuristic in Latin text) and addresses/places
following location cue words with typed placeholders (`[PHONE_1]`, `[EMAIL_1]`, ...).

Amount patterns and payment tokens (e.g. `5000 birr`, `telebirr`, `CBE Birr`, `ብር`) are NOT
redacted because they are detection signals.

The mapping lives strictly in memory within one request scope and is never logged or persisted.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Final, Literal

import yaml

RedactKind = Literal["phone", "email", "url", "handle", "number", "name", "place"]

LOCATION_CUES_FILE: Final = (
    Path(__file__).resolve().parents[2] / "data" / "lexicon" / "location_cues.yaml"
)

_PLACEHOLDER_PREFIX: Final[dict[RedactKind, str]] = {
    "phone": "PHONE",
    "email": "EMAIL",
    "url": "URL",
    "handle": "HANDLE",
    "number": "NUMBER",
    "name": "NAME",
    "place": "PLACE",
}

# ---- Compiled entity patterns

_EMAIL_RE = re.compile(r"(?<![\w.+\-])[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}(?![\w.])")

_URL_SCHEME_RE = re.compile(r"(?i)\b(?:https?|ftp|tg)://[^\s<>\"']+")
_URL_WWW_RE = re.compile(r"(?i)\bwww\.[^\s<>\"']+")
_URL_TME_RE = re.compile(r"(?i)\bt\.me/[A-Za-z0-9_+/.\-]+")
_URL_DOMAIN_RE = re.compile(
    r"(?<![\w.@/])[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\."
    r"(?:com|et|org|net|edu|gov|io|me|ly|co|info|biz|tv|app|dev)"
    r"(?:/[^\s,;!?\")\]>]*)?(?![\w.])",
    re.IGNORECASE,
)

_HANDLE_RE = re.compile(r"(?<![\w@])@[A-Za-z][A-Za-z0-9_]{2,31}\b")

# Phones: AI_SPEC Ethiopia pattern + international (+/00) + local 09/07 + 251 mobile/landline.
_PHONE_SPEC_RE = re.compile(r"(?<![\w.+])(?:\+?251|0)[\s\-]?\d{2}[\s\-]?\d{3}[\s\-]?\d{4}(?!\d)")
_PHONE_INTL_RE = re.compile(r"(?<![\w.])(?:\+|00)[1-9](?:[\s\-().]{0,2}\d){6,14}(?![\w])")
_PHONE_ET_MOBILE_RE = re.compile(r"(?<![\w\-])0[79](?:[\s\-]?\d){8}(?![\w\-])")
_PHONE_251_RE = re.compile(r"(?<![\w\-+])251[\s\-]?[1-9](?:[\s\-]?\d){8}(?![\w\-])")

# Long digit runs (bank accounts, IDs, card numbers): 8+ digits or 3+ separated groups.
_LONG_DIGITS_RE = re.compile(
    r"(?<![\w.+])\d{8,}(?![\w.])|(?<![\w.+])\d{3,4}(?:[\s\-]\d{3,4}){2,}(?![\w.])"
)
_CURRENCY_ADJACENT_AFTER = re.compile(
    r"^\s*(?:k\b)?\s*(?:birr|etb|telebirr|cbe\s*birr|br\b|ብር|usd|dollars?|\$)", re.IGNORECASE
)
_CURRENCY_ADJACENT_BEFORE = re.compile(
    r"(?:birr|etb|telebirr|cbe\s*birr|ብር|usd|\$)\s*$", re.IGNORECASE
)

# Already-redacted placeholder guard so redact() never double-redacts its own tags.
_EXISTING_PLACEHOLDER_RE = re.compile(r"\[(?:PHONE|EMAIL|URL|HANDLE|NUMBER|NAME|PLACE)_\d+\]")

# Capitalized-token heuristic for Latin names (excluding common English words & currencies).
_TITLE_WORD_RE = re.compile(r"\b[A-Z][a-z]{1,25}(?:[-'][A-Z][a-z]{1,25})?\b")
_SALUTATION_BEFORE_RE = re.compile(
    r"(?:^|[\s(\"'“])(?:hi|hello|hey|dear|mr\.?|mrs\.?|ms\.?|miss|dr\.?|prof\.?)\s+$",
    re.IGNORECASE,
)
_NON_NAME_CAPS: Final = frozenset(
    {
        "i",
        "the",
        "a",
        "an",
        "and",
        "or",
        "but",
        "if",
        "so",
        "for",
        "of",
        "on",
        "in",
        "at",
        "to",
        "from",
        "by",
        "with",
        "as",
        "is",
        "are",
        "was",
        "were",
        "be",
        "been",
        "being",
        "am",
        "have",
        "has",
        "had",
        "do",
        "does",
        "did",
        "will",
        "would",
        "shall",
        "should",
        "can",
        "could",
        "may",
        "might",
        "must",
        "not",
        "no",
        "yes",
        "ok",
        "okay",
        "you",
        "your",
        "yours",
        "he",
        "him",
        "his",
        "she",
        "her",
        "hers",
        "they",
        "them",
        "their",
        "we",
        "us",
        "our",
        "it",
        "its",
        "my",
        "mine",
        "me",
        "who",
        "what",
        "when",
        "where",
        "why",
        "how",
        "this",
        "that",
        "these",
        "those",
        "here",
        "there",
        "all",
        "some",
        "any",
        "every",
        "everyone",
        "someone",
        "anyone",
        "nobody",
        "nothing",
        "everything",
        "pay",
        "send",
        "transfer",
        "give",
        "deposit",
        "wire",
        "post",
        "leak",
        "share",
        "show",
        "upload",
        "publish",
        "spread",
        "expose",
        "call",
        "text",
        "answer",
        "reply",
        "stop",
        "please",
        "help",
        "save",
        "delete",
        "dont",
        "don't",
        "wait",
        "watch",
        "listen",
        "look",
        "read",
        "write",
        "come",
        "go",
        "get",
        "make",
        "tell",
        "ask",
        "keep",
        "let",
        "see",
        "hello",
        "hi",
        "hey",
        "dear",
        "thanks",
        "thank",
        "sorry",
        "now",
        "today",
        "tonight",
        "tomorrow",
        "yesterday",
        "morning",
        "evening",
        "night",
        "midnight",
        "deadline",
        "hours",
        "minutes",
        "days",
        "week",
        "month",
        "year",
        "birr",
        "etb",
        "telebirr",
        "cbe",
        "usd",
        "dollar",
        "dollars",
        "money",
        "cash",
        "bank",
        "telegram",
        "tiktok",
        "facebook",
        "instagram",
        "youtube",
        "whatsapp",
        "twitter",
        "signal",
        "ethiopia",
        "ethiopian",
        "amharic",
        "oromo",
        "oromoo",
        "tigrinya",
        "english",
        "monday",
        "tuesday",
        "wednesday",
        "thursday",
        "friday",
        "saturday",
        "sunday",
        "january",
        "february",
        "march",
        "april",
        "june",
        "july",
        "august",
        "september",
        "october",
        "november",
        "december",
        "code",
        "red",
        "danger",
        "protocol",
        "ai",
        "zagol",
        "ewla",
        "forwarded",
        "message",
        "photo",
        "photos",
        "picture",
        "pictures",
        "video",
        "videos",
        "nude",
        "nudes",
        "police",
        "report",
        "fake",
        "account",
        "profile",
        "page",
        "mr",
        "mrs",
        "ms",
        "miss",
        "dr",
        "prof",
    }
)


@dataclass(frozen=True, slots=True)
class _CueConfig:
    address_pattern: re.Pattern[str] | None
    admin_pattern: re.Pattern[str] | None
    spatial_pattern: re.Pattern[str] | None


@lru_cache(maxsize=2)
def _load_cues(path: str = str(LOCATION_CUES_FILE)) -> _CueConfig:
    p = Path(path)
    if not p.is_file():
        return _CueConfig(None, None, None)
    data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    addr_terms: list[str] = []
    admin_terms: list[str] = []
    spatial_terms: list[str] = []
    suffix_terms: list[str] = []
    for lang, block in data.items():
        if lang == "meta" or not isinstance(block, dict):
            continue
        addr_terms.extend(str(x) for x in block.get("address_prefixes", []) if x)
        admin_terms.extend(str(x) for x in block.get("admin_units", []) if x)
        spatial_terms.extend(str(x) for x in block.get("spatial_cues", []) if x)
        suffix_terms.extend(str(x) for x in block.get("place_suffixes", []) if x)

    def _alt(items: list[str]) -> str:
        return "|".join(re.escape(x) for x in sorted(set(items), key=len, reverse=True))

    addr_re = (
        re.compile(
            rf"(?i)\b(?:{_alt(addr_terms)})(?:\s+is)?\s*[:=]\s*([^\n.;!?]{{2,80}})"
            rf"|\b(?:{_alt(addr_terms)})\s+is\s+([A-Z0-9][^\n.;!?]{{1,60}})"
        )
        if addr_terms
        else None
    )
    admin_re = (
        re.compile(
            rf"(?i)\b(?:{_alt(admin_terms)})\s*(?::|#)?\s*([A-Za-z0-9\-]+(?:\s+[A-Z0-9][A-Za-z0-9\-]*)?)"
        )
        if admin_terms
        else None
    )
    suffix_alt = _alt(suffix_terms) if suffix_terms else r"street|road|avenue|building|mall"
    spatial_re = (
        re.compile(
            rf"\b(?:{_alt(spatial_terms)})\s+"
            rf"((?:[A-Z][A-Za-z0-9'\-]*(?:\s+[A-Z0-9][A-Za-z0-9'\-]*){{0,3}})"
            rf"|(?:[A-Za-z0-9'\-]+(?:\s+[A-Za-z0-9'\-]+){{0,2}}\s+(?:{suffix_alt})))\b",
            re.IGNORECASE,
        )
        if spatial_terms
        else None
    )
    return _CueConfig(addr_re, admin_re, spatial_re)


@dataclass(frozen=True, slots=True)
class RedactedSpan:
    start: int
    end: int
    placeholder: str
    kind: RedactKind


@dataclass(frozen=True, slots=True)
class _Candidate:
    start: int
    end: int
    kind: RedactKind
    priority: int


@dataclass(frozen=True, slots=True)
class RedactionResult:
    """In-memory redaction output with reversible placeholder map and span mapper."""

    original: str
    redacted: str
    mapping: dict[str, str]
    counts: dict[str, int]
    spans: tuple[RedactedSpan, ...]
    _orig_ranges: tuple[tuple[int, int], ...]

    def restore(self, text: str) -> str:
        """Replace placeholders back with original values (in-memory use only)."""
        out = text
        for placeholder, value in self.mapping.items():
            out = out.replace(placeholder, value)
        return out

    def to_original(self, start: int, end: int) -> tuple[int, int]:
        """Map a half-open span in `redacted` back to covering coordinates in `original`."""
        n_red = len(self.redacted)
        n_orig = len(self.original)
        if n_red == 0 or n_orig == 0:
            return 0, 0
        s = max(0, min(start, n_red))
        e = max(0, min(end, n_red))
        if s >= e:
            pos = self._orig_ranges[min(s, n_red - 1)][0]
            return pos, pos
        return self._orig_ranges[s][0], self._orig_ranges[e - 1][1]


def _trim_url_end(text: str, start: int, end: int) -> int:
    while end > start and text[end - 1] in ".,;!?'\"":
        end -= 1
    while (
        end > start
        and text[end - 1] in ")]}"
        and text[start:end].count("(") < text[start:end].count(")")
    ):
        end -= 1
    return end


def _is_sentence_start(text: str, pos: int) -> bool:
    i = pos - 1
    while i >= 0 and text[i].isspace():
        i -= 1
    return i < 0 or text[i] in ".!?\n:;"


def _collect_candidates(
    text: str, names_to_hide: Sequence[str], cues_path: str
) -> list[_Candidate]:
    cands: list[_Candidate] = []

    # 0. Emails (priority 1)
    for m in _EMAIL_RE.finditer(text):
        cands.append(_Candidate(m.start(), m.end(), "email", 1))

    # 1. URLs (priority 2)
    for rx in (_URL_SCHEME_RE, _URL_WWW_RE, _URL_TME_RE, _URL_DOMAIN_RE):
        for m in rx.finditer(text):
            end = _trim_url_end(text, m.start(), m.end())
            if end > m.start():
                cands.append(_Candidate(m.start(), end, "url", 2))

    # 2. @handles (priority 3)
    for m in _HANDLE_RE.finditer(text):
        cands.append(_Candidate(m.start(), m.end(), "handle", 3))

    # 3. Phones (priority 4)
    for rx in (_PHONE_SPEC_RE, _PHONE_INTL_RE, _PHONE_ET_MOBILE_RE, _PHONE_251_RE):
        for m in rx.finditer(text):
            cands.append(_Candidate(m.start(), m.end(), "phone", 4))

    # 4. Long digit runs (priority 5) — skip amounts adjacent to currency tokens
    for m in _LONG_DIGITS_RE.finditer(text):
        after = text[m.end() : m.end() + 20]
        before = text[max(0, m.start() - 20) : m.start()]
        if _CURRENCY_ADJACENT_AFTER.match(after) or _CURRENCY_ADJACENT_BEFORE.search(before):
            continue
        cands.append(_Candidate(m.start(), m.end(), "number", 5))

    # 5. User-supplied names_to_hide (priority 6)
    cleaned_names = sorted(
        {n.strip() for n in names_to_hide if len(n.strip()) >= 2}, key=len, reverse=True
    )
    for name in cleaned_names:
        pat = re.compile(rf"(?<!\w){re.escape(name)}(?!\w)", re.IGNORECASE)
        for m in pat.finditer(text):
            cands.append(_Candidate(m.start(), m.end(), "name", 6))

    # 6. Addresses / places following location cues (priority 7)
    cues = _load_cues(cues_path)
    if cues.address_pattern is not None:
        for m in cues.address_pattern.finditer(text):
            grp = 1 if m.group(1) is not None else 2
            s, e = m.span(grp)
            val = text[s:e].strip()
            if val:
                adj_s = s + text[s:e].index(val)
                cands.append(_Candidate(adj_s, adj_s + len(val), "place", 7))
    if cues.admin_pattern is not None:
        for m in cues.admin_pattern.finditer(text):
            s, e = m.span(1)
            if e > s:
                cands.append(_Candidate(s, e, "place", 7))
    if cues.spatial_pattern is not None:
        for m in cues.spatial_pattern.finditer(text):
            s, e = m.span(1)
            val = text[s:e].strip()
            # Keep spatial cue match only if it isn't purely a common lowercase non-place word.
            words = val.split()
            if val and not all(w.lower() in _NON_NAME_CAPS for w in words):
                cands.append(_Candidate(s, e, "place", 7))

    # 7. Capitalized-token heuristic for Latin names (priority 8)
    title_matches = list(_TITLE_WORD_RE.finditer(text))
    i = 0
    while i < len(title_matches):
        m = title_matches[i]
        word = m.group(0)
        if word.lower() in _NON_NAME_CAPS:
            i += 1
            continue
        # Group consecutive Title-Case non-stopword tokens separated by single space.
        j = i
        end_pos = m.end()
        while j + 1 < len(title_matches):
            nxt = title_matches[j + 1]
            between = text[end_pos : nxt.start()]
            if between == " " and nxt.group(0).lower() not in _NON_NAME_CAPS:
                j += 1
                end_pos = nxt.end()
            else:
                break
        multi = j > i
        salutation = bool(_SALUTATION_BEFORE_RE.search(text[max(0, m.start() - 16) : m.start()]))
        if multi or salutation or not _is_sentence_start(text, m.start()):
            cands.append(_Candidate(m.start(), end_pos, "name", 8))
        i = j + 1

    return cands


def _resolve_overlaps(text: str, candidates: list[_Candidate]) -> list[_Candidate]:
    blocked = [(m.start(), m.end()) for m in _EXISTING_PLACEHOLDER_RE.finditer(text)]
    # Sort by priority ascending, then longer span first, then earlier start.
    ordered = sorted(candidates, key=lambda c: (c.priority, -(c.end - c.start), c.start))
    chosen: list[_Candidate] = []
    for c in ordered:
        if any(c.start < e and s < c.end for s, e in blocked):
            continue
        if any(c.start < prev.end and prev.start < c.end for prev in chosen):
            continue
        chosen.append(c)
    chosen.sort(key=lambda c: c.start)
    return chosen


def redact(
    text: str,
    *,
    names_to_hide: Sequence[str] = (),
    cues_path: Path = LOCATION_CUES_FILE,
) -> RedactionResult:
    """Redact PII from `text` in memory, returning redacted text and reversible mapping."""
    candidates = _collect_candidates(text, names_to_hide, str(cues_path))
    chosen = _resolve_overlaps(text, candidates)

    counters: dict[RedactKind, int] = {}
    counts: dict[str, int] = {}
    seen_values: dict[tuple[RedactKind, str], str] = {}
    mapping: dict[str, str] = {}
    spans: list[RedactedSpan] = []

    out_parts: list[str] = []
    orig_ranges: list[tuple[int, int]] = []
    cursor = 0

    for c in chosen:
        if c.start > cursor:
            plain = text[cursor : c.start]
            out_parts.append(plain)
            for idx in range(cursor, c.start):
                orig_ranges.append((idx, idx + 1))

        raw_val = text[c.start : c.end]
        dedup_key = (c.kind, raw_val)
        placeholder = seen_values.get(dedup_key)
        if placeholder is None:
            num = counters.get(c.kind, 0) + 1
            counters[c.kind] = num
            placeholder = f"[{_PLACEHOLDER_PREFIX[c.kind]}_{num}]"
            seen_values[dedup_key] = placeholder
            mapping[placeholder] = raw_val

        counts[c.kind] = counts.get(c.kind, 0) + 1
        out_parts.append(placeholder)
        for _ in placeholder:
            orig_ranges.append((c.start, c.end))
        spans.append(RedactedSpan(c.start, c.end, placeholder, c.kind))
        cursor = c.end

    if cursor < len(text):
        out_parts.append(text[cursor:])
        for idx in range(cursor, len(text)):
            orig_ranges.append((idx, idx + 1))

    return RedactionResult(
        original=text,
        redacted="".join(out_parts),
        mapping=mapping,
        counts=counts,
        spans=tuple(spans),
        _orig_ranges=tuple(orig_ranges),
    )

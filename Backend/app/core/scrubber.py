"""Log scrubber (CLAUDE.md hard rule 2, ARCHITECTURE section 9).

A structlog processor that, for every event (ours and stdlib/foreign):
- drops values under content keys (body, text, message, content, prompt, filename, ...);
- replaces values under identifier keys (phone, email, ip, token, ...) with a keyed hash
  (random per-process key, so hashes correlate within one process but cannot be reversed or
  brute-forced offline);
- rewrites any phone number, email, URL, IPv4 address or @handle found in any string value,
  including the event message itself;
- reduces exception info to the exception type name (messages and tracebacks can carry content).

Keys are matched per token: `user_email`, `client-ip` and `accessToken` match; `zip` does not.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from collections.abc import Mapping, MutableMapping
from typing import Any, Final

DROP_KEYS: Final = frozenset(
    {
        "body",
        "text",
        "message",
        "content",
        "prompt",
        "filename",
        "caption",
        "ocr",
        "completion",
        "response",
        "payload",
        "query",
        "password",
        "secret",
        "authorization",
        "cookie",
    }
)
HASH_KEYS: Final = frozenset(
    {"phone", "msisdn", "email", "ip", "token", "username", "handle", "address"}
)
# structlog's own message key is "event"; it is pattern-scrubbed, never dropped.
RESERVED_KEYS: Final = frozenset({"event", "level", "timestamp", "logger", "request_id"})

DROPPED: Final = "[dropped]"
_HASH_KEY: Final = secrets.token_bytes(32)

_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_URL = re.compile(r"(?i)\b(?:https?|ftp|tg)://\S+|\bwww\.\S+|\bt\.me/\S+")
# International (+ or 00 prefix), Ethiopian local (09/07 + 8 digits) and 2519/2517 + 8 digits.
_PHONE = re.compile(
    r"(?<![\w.])(?:\+|00)\d(?:[\s\-().]{0,2}\d){7,14}(?![\w])"
    r"|(?<![\w\-])0[79](?:[\s\-]?\d){8}(?![\w\-])"
    r"|(?<![\w\-+])251[79]\d{8}(?![\w\-])"
)
_IPV4 = re.compile(r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w.])")
_HANDLE = re.compile(r"(?<![\w@])@[A-Za-z][A-Za-z0-9_]{3,31}\b")

_PATTERNS: Final = (
    (_EMAIL, "[email]"),  # before handle and url so the whole address is replaced
    (_URL, "[url]"),
    (_PHONE, "[phone]"),
    (_IPV4, "[ip]"),
    (_HANDLE, "[handle]"),
)

_TOKEN_SPLIT = re.compile(r"[_\-.\s]+|(?<=[a-z0-9])(?=[A-Z])")


def _tokens(key: str) -> set[str]:
    return {t.lower() for t in _TOKEN_SPLIT.split(key) if t}


def key_action(key: str) -> str | None:
    """Return "drop", "hash" or None for a log key."""
    if key in RESERVED_KEYS:
        return None
    toks = _tokens(key)
    if toks & DROP_KEYS:
        return "drop"
    if toks & HASH_KEYS:
        return "hash"
    return None


def keyed_hash(value: object) -> str:
    digest = hmac.new(_HASH_KEY, str(value).encode("utf-8"), hashlib.sha256).hexdigest()
    return f"[h:{digest[:12]}]"


def scrub_text(value: str) -> str:
    """Replace phone numbers, emails, URLs, IPv4 addresses and @handles in a string."""
    for pattern, repl in _PATTERNS:
        value = pattern.sub(repl, value)
    return value


def scrub_value(value: Any, depth: int = 0) -> Any:
    if depth > 6:
        return DROPPED
    if isinstance(value, str):
        return scrub_text(value)
    if isinstance(value, bytes | bytearray | memoryview):
        return f"[bytes:{len(value)}]"
    if isinstance(value, Mapping):
        return {str(k): _scrub_item(str(k), v, depth + 1) for k, v in value.items()}
    if isinstance(value, list | tuple | set | frozenset):
        return [scrub_value(v, depth + 1) for v in value]
    if value is None or isinstance(value, bool | int | float):
        return value
    return scrub_text(str(value))


def _scrub_item(key: str, value: Any, depth: int) -> Any:
    action = key_action(key)
    if action == "drop":
        return DROPPED
    if action == "hash":
        return keyed_hash(value) if value not in (None, "") else value
    return scrub_value(value, depth)


def _exc_type(exc_info: Any) -> str | None:
    if exc_info is True:
        import sys

        exc_info = sys.exc_info()
    if isinstance(exc_info, BaseException):
        return type(exc_info).__name__
    if isinstance(exc_info, tuple) and exc_info and exc_info[0] is not None:
        return str(exc_info[0].__name__)
    return None


def scrub_processor(
    logger: object, method_name: str, event_dict: MutableMapping[str, Any]
) -> MutableMapping[str, Any]:
    """structlog processor implementing the rules above. Must run last before rendering."""
    for k in ("exc_info", "exception", "stack_info", "stack"):
        if k in event_dict:
            raw = event_dict.pop(k)
            if k == "exc_info":
                name = _exc_type(raw)
                if name:
                    event_dict["exc_type"] = name
    event_dict.pop("positional_args", None)
    for key in list(event_dict):
        if key.startswith("_"):  # structlog internals (_record, _from_structlog)
            continue
        event_dict[key] = _scrub_item(key, event_dict[key], 0)
    return event_dict

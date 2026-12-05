"""Fixed-keyword SMS guidance; incoming message bodies are never persisted or echoed."""

from __future__ import annotations

from app.channels.content import guidance
from app.channels.schemas import SmsIn, SmsOut
from app.channels.ussd import UssdCatalog
from app.core.i18n import Lang

_LANGUAGE_KEYWORDS: dict[str, Lang] = {"EN": "en", "AM": "am", "OM": "om", "TI": "ti"}
_TOPICS = {
    "GUIDE": "safety_guide",
    "NOW": "what_to_do_now",
    "SERVICES": "nearest_services",
    "HELPLINE": "helplines",
}


def answer_keyword(catalog: UssdCatalog, body: SmsIn) -> SmsOut:
    language = _LANGUAGE_KEYWORDS.get(body.keyword, "en")
    topic = (
        "safety_guide"
        if body.keyword in _LANGUAGE_KEYWORDS or body.keyword == "HELP"
        else _TOPICS[body.keyword]
    )
    rendered = guidance(catalog, language=language, topic=topic)
    return SmsOut(
        text=rendered.text,
        language=language,
        needs_native_review=rendered.needs_native_review,
    )

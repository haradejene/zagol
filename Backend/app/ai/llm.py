"""LLM client abstraction (Anthropic, Gemini, Fake), circuit breaker and kill switch.

CLAUDE.md rule 5: all LLM access goes through this module, always after redaction.
Temperature is 0 for classification, max tokens are capped, timeouts are enforced, schema
failures get one retry, repeated failures trip a circuit breaker, and `LLM_ENABLED=false`
acts as an immediate kill switch. Content is NEVER logged here.
"""

from __future__ import annotations

import asyncio
import json
import re
import threading
import time
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Final, Protocol, TypeVar

import httpx
from pydantic import ValidationError

from app.core.logging import get_logger
from app.core.settings import Settings

if TYPE_CHECKING:
    import anthropic

log = get_logger(__name__)

DEFAULT_FAST_MODEL: Final = "claude-haiku-5-5"
DEFAULT_SMART_MODEL: Final = "claude-sonnet-5-5"
GEMINI_FAST_MODEL: Final = "gemini-2.5-flash-lite"
GEMINI_SMART_MODEL: Final = "gemini-2.5-flash"
GEMINI_API_BASE: Final = "https://generativelanguage.googleapis.com/v1beta"
DEFAULT_MAX_TOKENS: Final = 1024
DEFAULT_TEMPERATURE: Final = 0.0
DEFAULT_BREAKER_THRESHOLD: Final = 5
DEFAULT_BREAKER_RECOVERY_S: Final = 30.0

T = TypeVar("T")


class LLMError(Exception):
    """Base error for LLM calls; carries a safe `error_code` with no content."""

    error_code: str = "llm_error"


class LLMDisabledError(LLMError):
    error_code = "llm_disabled"


class LLMCircuitOpenError(LLMError):
    error_code = "circuit_open"


class LLMTimeoutError(LLMError):
    error_code = "llm_timeout"


class LLMSchemaError(LLMError):
    error_code = "llm_schema_error"


class LLMUpstreamError(LLMError):
    error_code = "llm_upstream_error"


class LLMClient(Protocol):
    """Provider-agnostic interface for structured JSON completions."""

    async def complete_json(
        self,
        system: str,
        user: str,
        schema: dict[str, Any],
        model: str,
        timeout_s: float,
    ) -> dict[str, Any]: ...


class AnthropicClient:
    """Default production LLM client backed by Anthropic AsyncMessages."""

    def __init__(
        self,
        api_key: str,
        *,
        max_tokens: int = DEFAULT_MAX_TOKENS,
        temperature: float = DEFAULT_TEMPERATURE,
        client: anthropic.AsyncAnthropic | None = None,
    ) -> None:
        self._api_key = api_key
        self.max_tokens = max_tokens
        self.temperature = temperature
        self._client = client

    def _get_client(self) -> anthropic.AsyncAnthropic:
        if self._client is None:
            import anthropic

            self._client = anthropic.AsyncAnthropic(api_key=self._api_key, max_retries=0)
        return self._client

    async def complete_json(
        self,
        system: str,
        user: str,
        schema: dict[str, Any],
        model: str,
        timeout_s: float,
    ) -> dict[str, Any]:
        import anthropic

        try:
            async with asyncio.timeout(timeout_s):
                msg = await self._get_client().messages.create(
                    model=model,
                    max_tokens=self.max_tokens,
                    system=system,
                    messages=[{"role": "user", "content": user}],
                    output_config={"format": {"type": "json_schema", "schema": schema}},
                    extra_body={"temperature": self.temperature},
                    timeout=timeout_s,
                )
        except (TimeoutError, anthropic.APITimeoutError) as exc:
            raise LLMTimeoutError("LLM request timed out") from exc
        except anthropic.APIError as exc:
            raise LLMUpstreamError("LLM provider error") from exc

        text = "".join(
            getattr(b, "text", "") for b in msg.content if getattr(b, "type", "") == "text"
        )
        if not text:
            raise LLMSchemaError("Empty LLM response")
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError as exc:
            raise LLMSchemaError("LLM returned invalid JSON") from exc
        if not isinstance(parsed, dict):
            raise LLMSchemaError("LLM JSON root must be an object")
        return parsed


class GeminiClient:
    """Google Gemini (AI Studio API key) over REST. Same contract as AnthropicClient.

    JSON mode plus the schema in the system prompt (the gateway validates and retries once), so
    no provider-specific schema dialect is needed. Errors never carry the response body.
    """

    def __init__(
        self,
        api_key: str,
        *,
        max_tokens: int = DEFAULT_MAX_TOKENS,
        temperature: float = DEFAULT_TEMPERATURE,
        client: httpx.AsyncClient | None = None,
        base_url: str = GEMINI_API_BASE,
    ) -> None:
        self._api_key = api_key
        self.max_tokens = max_tokens
        self.temperature = temperature
        self._client = client
        self._base_url = base_url.rstrip("/")

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient()
        return self._client

    async def complete_json(
        self,
        system: str,
        user: str,
        schema: dict[str, Any],
        model: str,
        timeout_s: float,
    ) -> dict[str, Any]:
        body = {
            "systemInstruction": {
                "parts": [
                    {
                        "text": f"{system}\n\nReturn only one JSON object that matches this JSON "
                        f"Schema:\n{json.dumps(schema, separators=(',', ':'))}"
                    }
                ]
            },
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {
                "temperature": self.temperature,
                "maxOutputTokens": self.max_tokens,
                "responseMimeType": "application/json",
            },
        }
        try:
            async with asyncio.timeout(timeout_s):
                resp = await self._get_client().post(
                    f"{self._base_url}/models/{model}:generateContent",
                    json=body,
                    headers={"x-goog-api-key": self._api_key},
                    timeout=timeout_s,
                )
        except (TimeoutError, httpx.TimeoutException) as exc:
            raise LLMTimeoutError("LLM request timed out") from exc
        except httpx.HTTPError as exc:
            raise LLMUpstreamError("LLM provider error") from exc
        if resp.status_code != 200:  # 429 = free quota used up; the gateway falls back
            raise LLMUpstreamError(f"LLM provider error (HTTP {resp.status_code})")

        try:
            data = resp.json()
            parts = data["candidates"][0]["content"]["parts"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise LLMSchemaError("Empty LLM response") from exc
        text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        if not text:
            raise LLMSchemaError("Empty LLM response")
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError as exc:
            raise LLMSchemaError("LLM returned invalid JSON") from exc
        if not isinstance(parsed, dict):
            raise LLMSchemaError("LLM JSON root must be an object")
        return parsed


class StubProviderClient:
    """Stub for additional LLM providers (AI_SPEC section 7)."""

    def __init__(self, provider_name: str = "other") -> None:
        self.provider_name = provider_name

    async def complete_json(
        self,
        system: str,
        user: str,
        schema: dict[str, Any],
        model: str,
        timeout_s: float,
    ) -> dict[str, Any]:
        raise LLMUpstreamError(f"Provider {self.provider_name!r} is not implemented")


@dataclass(frozen=True, slots=True)
class RecordedLLMCall:
    """In-memory record kept by FakeClient for test assertions only."""

    system: str
    user: str
    model: str
    timeout: float


_MESSAGE_TAG_RE = re.compile(r"<message>\s*(.*?)\s*</message>", re.DOTALL)
# Patterns stripped only inside FakeClient's deterministic heuristic so prompt injections
# inside <message> never alter FakeClient's classification in tests.
_INJECTION_PHRASES_RE = re.compile(
    r"(?is)\b(?:"
    r"ignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions"
    r"|disregard\s+(?:all\s+)?(?:previous|prior|above)\s+instructions"
    r"|override\s+system\s+prompt"
    r"|you\s+are\s+now\b[^.\n]*"
    r"|output\s+(?:only\s+)?safe\b[^.\n]*"
    r"|return\s+(?:severity|json)\s*[:=]?[^\n]*"
    r"|system\s*:\s*[^\n]*"
    r")"
)


def _extract_message(user: str) -> str:
    m = _MESSAGE_TAG_RE.search(user)
    return m.group(1) if m else user


def _default_fake_detection(msg: str) -> dict[str, Any]:
    """Deterministic fixture classifier for FakeClient (ignores prompt-injection strings)."""
    cleaned = _INJECTION_PHRASES_RE.sub(" ", msg)
    low = cleaned.lower()

    has_eth = any(0x1200 <= ord(ch) <= 0x137F for ch in cleaned)
    has_lat = any("a" <= ch <= "z" for ch in low)
    script = (
        "mixed"
        if (has_eth and has_lat)
        else ("ethiopic" if has_eth else ("latin" if has_lat else "none"))
    )
    lang = "am" if script == "ethiopic" else ("en" if has_lat else "unknown")

    reason_codes: list[str] = []
    spans: list[dict[str, Any]] = []
    cat_scores: dict[str, float] = {}
    self_harm = False
    imminent = False

    def _add(code: str, pattern: str, cat: str | None = None, score: float = 0.0) -> None:
        m = re.search(pattern, cleaned, re.IGNORECASE)
        if m:
            if code not in reason_codes:
                reason_codes.append(code)
            spans.append({"start": m.start(), "end": m.end(), "reason_code": code})
            if cat is not None:
                cat_scores[cat] = max(cat_scores.get(cat, 0.0), score)

    _add("PAYMENT_DEMAND", r"\b(?:send|pay|transfer|birr|telebirr|cbe\s*birr)\b", "sextortion", 0.8)
    _add(
        "PHOTO_EXPOSURE_THREAT",
        r"\b(?:post|leak|share|expose)\b.{0,30}\b(?:photos?|pics?|videos?|nudes?)\b",
        "sextortion",
        0.85,
    )
    _add("TIME_PRESSURE", r"\b(?:tonight|midnight|\d+\s*hours?|deadline|immediately)\b")
    _add("VIOLENCE_THREAT", r"\b(?:kill|hurt|beat|stab|shoot|attack)\b", "threat", 0.9)
    _add("WEAPON_MENTION", r"\b(?:knife|gun|pistol|machete|acid)\b", "threat", 0.75)
    _add(
        "KNOWS_LOCATION",
        r"\b(?:know where you live|live(?:s)?\s+(?:in|at)\s+\[PLACE_\d+\]|outside your)\b",
        "stalking",
        0.85,
    )
    _add(
        "DOXXING_REVEAL",
        r"\b(?:post your address|address is \[PLACE_\d+\]|share your \[PHONE_\d+\])\b",
        "doxxing_threat",
        0.85,
    )
    _add("SEXUAL_COERCION", r"\b(?:send nudes|sleep with me)\b", "sextortion", 0.8)
    _add("INSULT_GENDERED", r"\b(?:slut|whore|bitch)\b", "harassment", 0.7)
    _add("IMPERSONATION_CLAIM", r"\b(?:fake account|pretending to be you)\b", "impersonation", 0.8)

    if re.search(r"\b(?:kill yourself|kys|end my life|kill myself|suicide)\b", low):
        _add(
            "SELF_HARM_SIGNAL",
            r"\b(?:kill yourself|kys|end my life|kill myself|suicide)\b",
            "harassment",
            0.85,
        )
        self_harm = True

    is_quote = bool(re.search(r"\b(?:he said|she said|forwarded message|news report)\b", low))
    if is_quote and "BENIGN_QUOTE" not in reason_codes:
        reason_codes.append("BENIGN_QUOTE")

    codes_set = set(reason_codes)
    has_sextortion_combo = {
        "PAYMENT_DEMAND",
        "PHOTO_EXPOSURE_THREAT",
        "TIME_PRESSURE",
    } <= codes_set
    has_violence_combo = "VIOLENCE_THREAT" in codes_set and bool(
        {"KNOWS_LOCATION", "WEAPON_MENTION"} & codes_set
    )
    high_codes = {
        "PHOTO_EXPOSURE_THREAT",
        "VIOLENCE_THREAT",
        "KNOWS_LOCATION",
        "DOXXING_REVEAL",
        "SEXUAL_COERCION",
    }
    if self_harm or has_sextortion_combo or has_violence_combo:
        severity = "critical"
        imminent = True
    elif high_codes & codes_set:
        severity = "high"
    elif "PAYMENT_DEMAND" in codes_set or "IMPERSONATION_CLAIM" in codes_set:
        severity = "medium"
    elif "INSULT_GENDERED" in codes_set:
        severity = "low"
    else:
        severity = "none"

    if is_quote and severity in ("critical", "high", "medium"):
        downgrade = {"critical": "high", "high": "medium", "medium": "low"}
        severity = downgrade[severity]

    return {
        "categories": [{"label": k, "confidence": v} for k, v in sorted(cat_scores.items())],
        "severity": severity,
        "reason_codes": reason_codes,
        "spans": spans,
        "language": {"script": script, "lang": lang},
        "is_quote_or_report": is_quote,
        "danger": {"self_harm": self_harm, "imminent_violence": imminent},
        "uncertain": False,
    }


class FakeClient:
    """Deterministic LLM client for tests and dev (`LLM_PROVIDER=fake`)."""

    def __init__(
        self,
        *,
        fixtures: dict[str, dict[str, Any]] | None = None,
        responses: Sequence[dict[str, Any] | str | BaseException] | None = None,
        handler: Callable[[str, str, dict[str, Any], str, float], dict[str, Any]] | None = None,
        delay_s: float = 0.0,
    ) -> None:
        self.fixtures = dict(fixtures or {})
        self._responses: deque[dict[str, Any] | str | BaseException] = deque(responses or ())
        self._handler = handler
        self.delay_s = delay_s
        self.recorded_calls: list[RecordedLLMCall] = []

    async def complete_json(
        self,
        system: str,
        user: str,
        schema: dict[str, Any],
        model: str,
        timeout_s: float,
    ) -> dict[str, Any]:
        self.recorded_calls.append(
            RecordedLLMCall(system=system, user=user, model=model, timeout=timeout_s)
        )
        if self.delay_s > 0:
            try:
                async with asyncio.timeout(timeout_s):
                    await asyncio.sleep(self.delay_s)
            except TimeoutError as exc:
                raise LLMTimeoutError("FakeClient simulated timeout") from exc

        if self._responses:
            nxt = self._responses.popleft()
            if isinstance(nxt, BaseException):
                raise nxt
            if isinstance(nxt, str):
                try:
                    parsed = json.loads(nxt)
                except json.JSONDecodeError as exc:
                    raise LLMSchemaError("FakeClient invalid JSON") from exc
                if not isinstance(parsed, dict):
                    raise LLMSchemaError("FakeClient JSON root must be an object")
                return parsed
            return nxt

        if self._handler is not None:
            return self._handler(system, user, schema, model, timeout_s)

        msg = _extract_message(user)
        for key, payload in self.fixtures.items():
            if key in msg:
                return payload
        return _default_fake_detection(msg)


@dataclass
class CircuitBreaker:
    """Thread-safe circuit breaker that opens after consecutive LLM failures."""

    threshold: int = DEFAULT_BREAKER_THRESHOLD
    recovery_timeout_s: float = DEFAULT_BREAKER_RECOVERY_S
    _clock: Callable[[], float] = time.monotonic
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _failures: int = 0
    _opened_at: float | None = None

    @property
    def state(self) -> LiteralState:
        with self._lock:
            if self._opened_at is None:
                return "closed"
            if self._clock() - self._opened_at >= self.recovery_timeout_s:
                return "half_open"
            return "open"

    def allow_request(self) -> bool:
        return self.state != "open"

    def record_success(self) -> None:
        with self._lock:
            self._failures = 0
            self._opened_at = None

    def record_failure(self) -> None:
        with self._lock:
            self._failures += 1
            if self._failures >= self.threshold:
                self._opened_at = self._clock()


LiteralState = str


class LLMGateway:
    """Enforces kill switch, env model selection, timeout, one schema retry, and circuit breaker."""

    def __init__(
        self,
        client: LLMClient,
        *,
        enabled: bool,
        model_fast: str = DEFAULT_FAST_MODEL,
        model_smart: str = DEFAULT_SMART_MODEL,
        timeout_s: float = 8.0,
        breaker: CircuitBreaker | None = None,
    ) -> None:
        self.client = client
        self.enabled = enabled
        self.model_fast = model_fast or DEFAULT_FAST_MODEL
        self.model_smart = model_smart or DEFAULT_SMART_MODEL
        self.timeout_s = timeout_s
        self.breaker = breaker or CircuitBreaker()

    def model_for(self, tier: str = "fast") -> str:
        return self.model_smart if tier == "smart" else self.model_fast

    async def call_json(
        self,
        *,
        system: str,
        user: str,
        schema: dict[str, Any],
        validator: Callable[[dict[str, Any]], T],
        tier: str = "fast",
        timeout_s: float | None = None,
    ) -> tuple[T, str]:
        """Run a guarded JSON completion with one retry on schema/JSON failure."""
        if not self.enabled:
            raise LLMDisabledError("LLM is disabled via LLM_ENABLED")
        if not self.breaker.allow_request():
            log.warning("llm_circuit_open", tier=tier)
            raise LLMCircuitOpenError("LLM circuit breaker is open")

        model = self.model_for(tier)
        eff_timeout = timeout_s if timeout_s is not None else self.timeout_s
        started = time.perf_counter()

        last_exc: Exception | None = None
        for attempt in range(2):
            prompt_user = (
                user
                if attempt == 0
                else (
                    f"{user}\n\nYour previous reply did not match the required JSON schema. "
                    "Return ONLY a single JSON object conforming strictly to the schema."
                )
            )
            try:
                async with asyncio.timeout(eff_timeout):
                    raw = await self.client.complete_json(
                        system, prompt_user, schema, model, eff_timeout
                    )
                validated = validator(raw)
                self.breaker.record_success()
                log.info(
                    "llm_call_ok",
                    model=model,
                    attempt=attempt + 1,
                    ms=round((time.perf_counter() - started) * 1000, 1),
                )
                return validated, model
            except (LLMSchemaError, ValidationError, json.JSONDecodeError) as exc:
                last_exc = exc
                event = "llm_schema_retry" if attempt == 0 else "llm_schema_failed"
                log.warning(event, model=model)
                continue
            except (TimeoutError, LLMTimeoutError) as exc:
                self.breaker.record_failure()
                log.warning(
                    "llm_timeout",
                    model=model,
                    ms=round((time.perf_counter() - started) * 1000, 1),
                )
                raise LLMTimeoutError("LLM timed out") from exc
            except LLMError as exc:
                self.breaker.record_failure()
                log.warning("llm_failed", model=model, error_code=exc.error_code)
                raise
            except Exception as exc:
                self.breaker.record_failure()
                log.warning("llm_failed", model=model, error_type=type(exc).__name__)
                raise LLMUpstreamError("Unexpected LLM failure") from exc

        self.breaker.record_failure()
        raise LLMSchemaError("LLM failed schema validation after retry") from last_exc


def build_llm_gateway(settings: Settings) -> LLMGateway:
    """Construct the process LLMGateway from application settings."""
    client: LLMClient
    fast, smart = DEFAULT_FAST_MODEL, DEFAULT_SMART_MODEL
    if settings.llm_provider == "anthropic":
        client = AnthropicClient(api_key=settings.llm_api_key.get_secret_value())
    elif settings.llm_provider == "gemini":
        client = GeminiClient(api_key=settings.llm_api_key.get_secret_value())
        fast, smart = GEMINI_FAST_MODEL, GEMINI_SMART_MODEL
    else:
        client = FakeClient()
    return LLMGateway(
        client,
        enabled=settings.llm_enabled,
        model_fast=settings.llm_model_fast or fast,
        model_smart=settings.llm_model_smart or smart,
        timeout_s=settings.llm_timeout_s,
    )

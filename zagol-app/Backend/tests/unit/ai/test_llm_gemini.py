"""Gemini client (LLM_PROVIDER=gemini): request shape, JSON parsing and failure mapping.

Uses httpx.MockTransport, so nothing leaves the machine. Synthetic text only.
"""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from app.ai.llm import (
    GEMINI_FAST_MODEL,
    GEMINI_SMART_MODEL,
    GeminiClient,
    LLMSchemaError,
    LLMUpstreamError,
    build_llm_gateway,
)
from app.core.settings import Settings

SCHEMA = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]}


def _client(handler: Any) -> GeminiClient:
    return GeminiClient(
        "synthetic-key", client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )


def _reply(text: str) -> dict[str, Any]:
    return {"candidates": [{"content": {"parts": [{"text": text}]}}]}


async def test_sends_json_mode_with_key_header_and_parses_reply() -> None:
    seen: dict[str, Any] = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["url"] = str(req.url)
        seen["key"] = req.headers.get("x-goog-api-key")
        seen["body"] = json.loads(req.content)
        return httpx.Response(200, json=_reply('{"ok": true}'))

    out = await _client(handler).complete_json("sys", "synthetic user text", SCHEMA, "m-1", 5.0)
    assert out == {"ok": True}
    assert seen["url"].endswith("/models/m-1:generateContent")
    assert seen["key"] == "synthetic-key"
    assert "key=" not in seen["url"]  # the key never goes in the URL
    cfg = seen["body"]["generationConfig"]
    assert cfg["responseMimeType"] == "application/json"
    assert cfg["temperature"] == 0.0
    assert '"required":["ok"]' in seen["body"]["systemInstruction"]["parts"][0]["text"]


async def test_quota_error_is_upstream_and_hides_the_body() -> None:
    def handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"error": {"message": "secret detail"}})

    with pytest.raises(LLMUpstreamError) as exc:
        await _client(handler).complete_json("s", "u", SCHEMA, "m", 5.0)
    assert "secret detail" not in str(exc.value)


async def test_bad_json_is_a_schema_error() -> None:
    def handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_reply("not json"))

    with pytest.raises(LLMSchemaError):
        await _client(handler).complete_json("s", "u", SCHEMA, "m", 5.0)


def test_gateway_uses_gemini_defaults() -> None:
    cfg = Settings(
        app_env="test", llm_provider="gemini", llm_api_key=SecretStr("k"), llm_enabled=True
    )
    gw = build_llm_gateway(cfg)
    assert isinstance(gw.client, GeminiClient)
    assert gw.model_for("fast") == GEMINI_FAST_MODEL
    assert gw.model_for("smart") == GEMINI_SMART_MODEL

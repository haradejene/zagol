"""Recorded-update helpers for bot tests: a fake aiogram session and synthetic Update payloads."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.methods import SendMessage, TelegramMethod

TEST_TOKEN = "123456:synthetic-token"


class FakeTelegramSession(BaseSession):
    """Captures outbound Bot API calls in memory (no network)."""

    def __init__(self, *, fail_chats: set[int] | None = None) -> None:
        super().__init__()
        self.sent_messages: list[dict[str, Any]] = []
        self.fail_chats = fail_chats or set()

    async def make_request(
        self,
        bot: Bot,
        method: TelegramMethod[Any],
        timeout: int | None = None,  # noqa: ASYNC109
    ) -> Any:
        if isinstance(method, SendMessage):
            if method.chat_id in self.fail_chats:
                raise RuntimeError("synthetic: bot was blocked by the user")
            self.sent_messages.append({"chat_id": method.chat_id, "text": method.text})
            return {
                "message_id": len(self.sent_messages),
                "date": 1_800_000_000,
                "chat": {"id": method.chat_id, "type": "private"},
                "text": method.text,
            }
        return True

    async def stream_content(
        self,
        url: str,
        headers: dict[str, Any] | None = None,
        timeout: int = 30,  # noqa: ASYNC109
        chunk_size: int = 65536,
        raise_for_status: bool = True,
    ) -> AsyncIterator[bytes]:
        if False:
            yield b""

    async def close(self) -> None:
        return None


def fake_bot(session: FakeTelegramSession) -> Bot:
    return Bot(token=TEST_TOKEN, session=session)


def tg_update(
    update_id: int, *, user_id: int, chat_id: int | None = None, text: str, lang: str = "en"
) -> dict[str, Any]:
    """A synthetic private-chat message update (recorded-fixture shape)."""
    return {
        "update_id": update_id,
        "message": {
            "message_id": update_id,
            "date": 1_800_000_000,
            "chat": {"id": chat_id or user_id, "type": "private"},
            "from": {
                "id": user_id,
                "is_bot": False,
                "first_name": "Synthetic",
                "language_code": lang,
            },
            "text": text,
        },
    }

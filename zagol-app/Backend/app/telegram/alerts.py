"""Circle alert sender interface for Telegram (implemented in Prompt 15)."""

from __future__ import annotations

from typing import Protocol


class CircleAlertSender(Protocol):
    """Interface used by Prompt 15 (Trusted Circle) to deliver content-free alerts via Telegram."""

    async def send_alert(self, chat_id: int, text: str) -> bool: ...


class TelegramCircleAlertSender:
    """Default CircleAlertSender backed by an aiogram Bot instance."""

    def __init__(self, bot: object) -> None:
        self._bot = bot

    async def send_alert(self, chat_id: int, text: str) -> bool:
        send_message = getattr(self._bot, "send_message", None)
        if send_message is None:
            return False
        await send_message(chat_id=chat_id, text=text)
        return True

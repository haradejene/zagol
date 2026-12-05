"""aiogram 3 Dispatcher and Bot factory (no global mutable state)."""

from __future__ import annotations

from aiogram import Bot, Dispatcher

from app.core.settings import Settings
from app.telegram.handlers import build_tg_router


def create_dispatcher() -> Dispatcher:
    dp = Dispatcher()
    dp.include_router(build_tg_router())
    return dp


def create_bot(settings: Settings) -> Bot | None:
    token = settings.telegram_bot_token.get_secret_value().strip()
    if not token:
        return None
    return Bot(token=token)

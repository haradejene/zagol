"""Sign synthetic Telegram Login Widget payloads the way Telegram does (test-only)."""

from __future__ import annotations

import hashlib
import hmac
import time

from app.auth.telegram_login import data_check_string

TEST_BOT_TOKEN = "123456:synthetic-test-bot-token"


def signed_payload(
    telegram_id: int, *, bot_token: str = TEST_BOT_TOKEN, auth_date: int | None = None,
    **extra: object,
) -> dict[str, object]:  # fmt: skip
    payload: dict[str, object] = {
        "id": telegram_id,
        "auth_date": int(time.time()) if auth_date is None else auth_date,
        **extra,
    }
    secret = hashlib.sha256(bot_token.encode()).digest()
    payload["hash"] = hmac.new(
        secret, data_check_string(payload).encode(), hashlib.sha256
    ).hexdigest()
    return payload

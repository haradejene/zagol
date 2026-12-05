"""Telegram Login Widget verification (https://core.telegram.org/widgets/login#checking-authorization).

data_check_string = every received field except `hash`, sorted by key, as `key=value` joined by
newlines. secret = SHA-256(bot_token). Valid when HMAC-SHA256(secret, data_check_string) == hash
and `auth_date` is fresh. Replay within the freshness window is blocked by the router with a
one-time Redis marker. Only the numeric Telegram id is kept; names, username and photo are
discarded and never logged.
"""

from __future__ import annotations

import hashlib
import hmac
from collections.abc import Mapping
from dataclasses import dataclass

FUTURE_SKEW_S = 30


class TelegramAuthError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True, slots=True)
class TelegramAuth:
    telegram_id: int
    auth_date: int
    signature: str  # the payload hash, used only as the replay marker


def data_check_string(payload: Mapping[str, object]) -> str:
    return "\n".join(f"{k}={payload[k]}" for k in sorted(payload) if k != "hash")


def verify_login(
    payload: Mapping[str, object], bot_token: str, *, now: int, max_age_s: int
) -> TelegramAuth:
    if not bot_token:
        raise TelegramAuthError("telegram_not_configured")
    received = str(payload.get("hash", ""))
    secret = hashlib.sha256(bot_token.encode()).digest()
    expected = hmac.new(secret, data_check_string(payload).encode(), hashlib.sha256).hexdigest()
    if not received or not hmac.compare_digest(expected, received.lower()):
        raise TelegramAuthError("telegram_bad_signature")
    try:
        auth_date = int(str(payload["auth_date"]))
        telegram_id = int(str(payload["id"]))
    except (KeyError, ValueError) as exc:
        raise TelegramAuthError("telegram_bad_payload") from exc
    if auth_date > now + FUTURE_SKEW_S:
        raise TelegramAuthError("telegram_auth_in_future")
    if now - auth_date > max_age_s:
        raise TelegramAuthError("telegram_auth_expired")
    return TelegramAuth(telegram_id=telegram_id, auth_date=auth_date, signature=received.lower())

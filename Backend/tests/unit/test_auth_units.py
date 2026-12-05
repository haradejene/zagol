"""S4 unit tests: Telegram verification, TOTP (RFC 6238), phones, account codes, tokens, policy."""

from __future__ import annotations

import time
import uuid

import pytest
from fastapi import Depends, FastAPI
from fastapi.routing import APIRoute

from app.auth.keybag import KeySlot
from app.auth.otp import normalize_phone
from app.auth.rbac import TIER1_PREFIXES, require_user, require_verified, route_requires_verified
from app.auth.service import new_account_code, normalize_account_code
from app.auth.sessions import device_label
from app.auth.telegram_login import TelegramAuthError, verify_login
from app.auth.tokens import csrf_token, identifier_hash, token_hash
from app.auth.totp import hotp, totp, verify
from tests.helpers.telegram import TEST_BOT_TOKEN, signed_payload

NOW = 1_800_000_000


def test_telegram_valid_payload() -> None:
    p = signed_payload(42, auth_date=NOW - 10, first_name="Synthetic", username="synthetic_user")
    auth = verify_login(p, TEST_BOT_TOKEN, now=NOW, max_age_s=300)
    assert auth.telegram_id == 42


@pytest.mark.parametrize(
    ("mutate", "code"),
    [
        (lambda p: p.update(id=43), "telegram_bad_signature"),
        (lambda p: p.update(hash="0" * 64), "telegram_bad_signature"),
        (lambda p: p.pop("hash"), "telegram_bad_signature"),
        (lambda p: p.update(first_name="Added"), "telegram_bad_signature"),
    ],
)
def test_telegram_tampering_rejected(mutate: object, code: str) -> None:
    p = signed_payload(42, auth_date=NOW)
    mutate(p)  # type: ignore[operator]
    with pytest.raises(TelegramAuthError) as ei:
        verify_login(p, TEST_BOT_TOKEN, now=NOW, max_age_s=300)
    assert ei.value.code == code


def test_telegram_wrong_bot_stale_and_future() -> None:
    with pytest.raises(TelegramAuthError, match="bad_signature"):
        verify_login(signed_payload(1, auth_date=NOW, bot_token="9:other"), TEST_BOT_TOKEN,
                     now=NOW, max_age_s=300)  # fmt: skip
    with pytest.raises(TelegramAuthError, match="expired"):
        verify_login(signed_payload(1, auth_date=NOW - 301), TEST_BOT_TOKEN, now=NOW, max_age_s=300)
    with pytest.raises(TelegramAuthError, match="future"):
        verify_login(signed_payload(1, auth_date=NOW + 60), TEST_BOT_TOKEN, now=NOW, max_age_s=300)
    with pytest.raises(TelegramAuthError, match="not_configured"):
        verify_login(signed_payload(1, auth_date=NOW), "", now=NOW, max_age_s=300)


# RFC 6238 Appendix B (SHA-1 seed "12345678901234567890"), truncated to 6 digits.
RFC_SECRET_B32 = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"


@pytest.mark.parametrize(
    ("t", "code8"),
    [(59, "94287082"), (1111111109, "07081804"), (1111111111, "14050471"),
     (1234567890, "89005924"), (2000000000, "69279037"), (20000000000, "65353130")],
)  # fmt: skip
def test_totp_rfc6238_vectors(t: int, code8: str) -> None:
    assert totp(RFC_SECRET_B32, at=t, digits=8) == code8
    assert totp(RFC_SECRET_B32, at=t) == code8[-6:]


def test_totp_verify_window_and_format() -> None:
    now = time.time()
    code = totp(RFC_SECRET_B32, at=now - 30)
    assert verify(RFC_SECRET_B32, code, at=now) is not None
    assert verify(RFC_SECRET_B32, code, at=now + 90) is None
    assert verify(RFC_SECRET_B32, "12345", at=now) is None
    assert hotp(b"12345678901234567890", 0) == "755224"  # RFC 4226


@pytest.mark.parametrize(
    ("raw", "e164"),
    [("0911223344", "+251911223344"), ("09 11 22 33 44", "+251911223344"),
     ("251711223344", "+251711223344"), ("+251-911-223-344", "+251911223344"),
     ("00251911223344", "+251911223344"), ("+14155550199", "+14155550199")],
)  # fmt: skip
def test_normalize_phone(raw: str, e164: str) -> None:
    assert normalize_phone(raw) == e164


@pytest.mark.parametrize("bad", ["12345", "091122334", "+0123456789", "phone", "+2519112233445566"])
def test_normalize_phone_rejects(bad: str) -> None:
    with pytest.raises(ValueError, match="invalid phone"):
        normalize_phone(bad)


def test_account_codes() -> None:
    code = new_account_code()
    assert len(code) == 19
    assert normalize_account_code(code.lower().replace("-", "")) == code
    with pytest.raises(ValueError, match="invalid account code"):
        normalize_account_code("short")
    assert normalize_account_code("oooo-iiii-llll-0000") == "0000-1111-1111-0000"


def test_token_and_identifier_hashes() -> None:
    k, p = b"k" * 32, b"p" * 32
    assert len(token_hash(k, "t")) == 32
    assert token_hash(k, "t") != token_hash(b"x" * 32, "t")
    assert identifier_hash(p, "phone", "+251911223344") != identifier_hash(
        p, "code", "+251911223344"
    )
    sid = uuid.uuid4()
    assert csrf_token(k, sid) == csrf_token(k, sid) != csrf_token(k, uuid.uuid4())


def test_device_label_is_coarse() -> None:
    assert device_label("Mozilla/5.0 (Linux; Android 14; Pixel 8)") == "Android"
    assert device_label(None) == "Other"


def test_keyslot_validation() -> None:
    kdf = {"alg": "argon2id13", "opslimit": 2, "memlimit": 67108864, "salt": "A" * 22}
    ok = KeySlot.model_validate({"public_key": "A" * 43, "wrapped_private_key": "B" * 96,
                                 "kdf_params": kdf})  # fmt: skip
    assert len(ok.public_key) == 32
    with pytest.raises(ValueError, match="32 bytes"):
        KeySlot.model_validate({"public_key": "A" * 20, "wrapped_private_key": "B" * 96,
                                "kdf_params": kdf})  # fmt: skip


def test_route_policy_detects_verified_dependency() -> None:
    app = FastAPI()

    @app.get("/api/v1/cases", dependencies=[Depends(require_user)])
    async def ok() -> None: ...

    @app.get("/api/v1/community", dependencies=[Depends(require_verified)])
    async def community() -> None: ...

    routes = {r.path: r for r in app.routes if isinstance(r, APIRoute)}
    assert not route_requires_verified(routes["/api/v1/cases"])
    assert route_requires_verified(routes["/api/v1/community"])


def test_fr_reg_4_no_safety_route_requires_tier2(app: FastAPI) -> None:
    """FR-REG-4 guard over the real app: grows automatically as modules add routes."""
    offenders = [
        r.path
        for r in app.routes
        if isinstance(r, APIRoute)
        and r.path.startswith(TIER1_PREFIXES)
        and route_requires_verified(r)
    ]
    assert offenders == []

"""S2: settings fail fast in prod without echoing secret values."""

from __future__ import annotations

import pytest

from app.core.settings import InsecureSettingsError, Settings

GOOD = {
    "app_env": "prod",
    "secret_key": "k" * 40,
    "hmac_pepper": "p" * 40,
    "s3_access_key": "AKIAPRODEXAMPLE",
    "s3_secret_key": "s3-secret-value-0123456789",
    "server_signing_key_path": "/run/secrets/signing.key",
}


def test_dev_defaults_load() -> None:
    assert Settings(app_env="dev").app_env == "dev"


def test_prod_good_config_loads() -> None:
    assert Settings(**GOOD).app_env == "prod"  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("override", "names"),
    [
        ({"secret_key": ""}, ["SECRET_KEY"]),
        ({"hmac_pepper": "change-me-dev-only-xxxxxxxxxxxxxxxxxxxxxxxx"}, ["HMAC_PEPPER"]),
        ({"secret_key": "short-but-real"}, ["SECRET_KEY"]),
        ({"s3_secret_key": ""}, ["S3_SECRET_KEY"]),
        ({"server_signing_key_path": ""}, ["SERVER_SIGNING_KEY_PATH"]),
        ({"argon2_profile": "min"}, ["ARGON2_PROFILE"]),
        ({"telegram_bot_token": "123:abc"}, ["TELEGRAM_WEBHOOK_SECRET"]),
        (
            {"llm_enabled": True, "llm_provider": "anthropic", "llm_api_key": ""},
            ["LLM_API_KEY"],
        ),
        ({"sms_provider": "twilio"}, ["SMS_API_KEY"]),
    ],
)
def test_prod_fails_fast_naming_vars(override: dict[str, object], names: list[str]) -> None:
    with pytest.raises(InsecureSettingsError) as ei:
        Settings(**{**GOOD, **override})  # type: ignore[arg-type]
    msg = str(ei.value)
    for n in names:
        assert n in msg
    for secret in (GOOD["secret_key"], GOOD["hmac_pepper"], GOOD["s3_secret_key"], "short-but"):
        assert secret not in msg


def test_cors_wildcard_rejected_and_csv_parsed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CORS_ORIGINS", "https://a.test, https://b.test")
    monkeypatch.setenv("TRUSTED_PROXIES", "10.0.0.1")
    s = Settings()
    assert s.cors_origins == ["https://a.test", "https://b.test"]
    assert s.trusted_proxies == ["10.0.0.1"]
    monkeypatch.setenv("CORS_ORIGINS", "*")
    with pytest.raises(InsecureSettingsError):
        Settings()


def test_secrets_not_in_repr() -> None:
    s = Settings(**GOOD)  # type: ignore[arg-type]
    assert GOOD["hmac_pepper"] not in repr(s)

"""Typed application settings loaded from the environment (ARCHITECTURE section 8).

Secrets are `SecretStr` so they never appear in reprs or logs. In `prod`, missing or placeholder
secrets fail fast at startup with `InsecureSettingsError`, which names the variables but never
echoes their values (a pydantic ValidationError would include the input values).
"""

from __future__ import annotations

from functools import lru_cache
from typing import Annotated, Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

PLACEHOLDER_PREFIXES = ("change-me", "changeme", "dev-only", "test")
MIN_SECRET_LEN = 32


class InsecureSettingsError(RuntimeError):
    """Raised when prod settings are missing or insecure. Message holds variable names only."""


def _blank(value: SecretStr) -> bool:
    raw = value.get_secret_value().strip()
    return not raw or raw.lower().startswith(PLACEHOLDER_PREFIXES)


class Settings(BaseSettings):
    """All runtime configuration. Values come from env vars or a local `.env` (never committed)."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: Literal["dev", "test", "prod"] = "dev"
    secret_key: SecretStr = SecretStr("")
    hmac_pepper: SecretStr = SecretStr("")
    rate_limit_salt_rotation: Literal["daily"] = "daily"

    database_url: str = "postgresql+asyncpg://zagol:zagol@127.0.0.1:5432/zagol"
    # Role the API switches to on every connection (least privilege, ARCH §9). Empty = no switch.
    db_role: Literal["zagol_app", ""] = "zagol_app"
    redis_url: str = "redis://127.0.0.1:6379/0"

    # "s3": S3-compatible object storage (MinIO, Backblaze B2, R2...). "postgres": blobs in the
    # app database (table object_store), for small deployments without object storage.
    storage_backend: Literal["s3", "postgres"] = "s3"
    s3_endpoint: str = "http://127.0.0.1:9000"
    s3_region: str = "us-east-1"
    s3_access_key: SecretStr = SecretStr("")
    s3_secret_key: SecretStr = SecretStr("")
    s3_bucket: str = "zagol-evidence"
    s3_id_bucket: str = "zagol-id-images"

    server_signing_key_path: str = ""
    # Public verification page for pack QR codes, e.g. https://<domain>/verify (TODO: domain).
    pack_verify_url: str = ""
    jwt_issuer: str = "zagol"

    telegram_bot_token: SecretStr = SecretStr("")
    telegram_webhook_secret: SecretStr = SecretStr("")
    telegram_bot_username: str = ""  # for t.me deep links (circle invitations)

    sms_provider: Literal["console", "africastalking", "twilio"] = "console"
    sms_api_key: SecretStr = SecretStr("")

    llm_provider: Literal["fake", "anthropic", "gemini"] = "fake"
    llm_api_key: SecretStr = SecretStr("")
    llm_model_fast: str = ""
    llm_model_smart: str = ""
    llm_timeout_s: float = Field(default=8.0, gt=0)
    llm_enabled: bool = False

    embeddings_model: str = ""  # "" -> fastembed multilingual MiniLM ("hashing" in test)
    # Assistant KB (AI_SPEC 15). auto: in-process index in test, pgvector otherwise.
    kb_backend: Literal["auto", "memory", "pgvector"] = "auto"
    kb_top_k: int = Field(default=4, ge=1, le=10)
    kb_min_similarity: float | None = Field(default=None, ge=0.0, le=1.0)
    # Stage-1 artifact (AI_SPEC 5). Prod pins the Ed25519 public key (base64, 32 bytes).
    stage1_model_dir: str = "models/stage1"
    stage1_public_key: str = ""
    ocr_enabled: bool = False
    ocr_max_bytes: int = Field(default=5_242_880, ge=1024)
    ocr_timeout_s: float = Field(default=10.0, gt=0)
    tesseract_cmd: str = "tesseract"
    vault_item_max_bytes: int = Field(default=16_777_216, ge=1024)

    k_anon_min: int = Field(default=10, ge=2)
    id_image_ttl_hours: int = Field(default=24, ge=1, le=168)  # default 24h, hard max 7 days
    alert_ttl_days: int = Field(default=30, ge=1)
    circle_invite_ttl_hours: int = Field(default=168, ge=1)
    circle_max_contacts: int = Field(default=5, ge=1, le=5)
    ussd_session_ttl_s: int = Field(default=180, ge=30, le=600)

    # Tier 2 verification (S19). Only the simulated demo provider is enabled by default.
    verification_provider: Literal["simulated"] = "simulated"
    verification_id_max_bytes: int = Field(default=5_242_880, ge=1024)
    verification_signed_url_ttl_s: int = Field(default=60, ge=10, le=300)
    verification_auto_approve_score: float = Field(default=0.85, ge=0.5, le=1.0)
    verification_review_min_score: float = Field(default=0.55, ge=0.0, le=0.99)
    verification_fixture_path: str = ""
    id_image_encryption_key: SecretStr = SecretStr("")

    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    # HTTP edge (security.py). Comma-separated in env.
    cors_origins: Annotated[list[str], NoDecode] = Field(default_factory=list)
    trusted_proxies: Annotated[list[str], NoDecode] = Field(default_factory=lambda: ["127.0.0.1"])
    max_body_bytes: int = Field(default=1_048_576, ge=1024)

    readiness_timeout_s: float = Field(default=2.0, gt=0)

    # Auth (S4)
    access_ttl_s: int = Field(default=900, ge=60)  # access cookie lifetime
    session_ttl_days: int = Field(default=30, ge=1)  # absolute refresh lifetime
    session_idle_days: int = Field(default=7, ge=1)  # FR-AUTH-1: expire after inactivity
    telegram_login_max_age_s: int = Field(default=300, ge=30)
    otp_ttl_s: int = Field(default=300, ge=60)
    otp_max_attempts: int = Field(default=5, ge=1)
    login_lock_s: int = Field(default=900, ge=60)
    argon2_profile: Literal["moderate", "interactive", "min"] = "interactive"
    admin_mfa_max_age_s: int = Field(default=43_200, ge=300)

    @field_validator("cors_origins", "trusted_proxies", mode="before")
    @classmethod
    def _split_csv(cls, v: object) -> object:
        if isinstance(v, str):
            return [p.strip() for p in v.split(",") if p.strip()]
        return v

    @field_validator("cors_origins")
    @classmethod
    def _no_wildcard_origin(cls, v: list[str]) -> list[str]:
        if "*" in v:
            raise InsecureSettingsError("CORS_ORIGINS must be an explicit allowlist, not '*'")
        return v

    @model_validator(mode="after")
    def _prod_fail_fast(self) -> Settings:
        if self.app_env != "prod":
            return self
        problems: list[str] = []
        for name in ("secret_key", "hmac_pepper"):
            value: SecretStr = getattr(self, name)
            if _blank(value) or len(value.get_secret_value()) < MIN_SECRET_LEN:
                problems.append(f"{name.upper()} (missing, placeholder or too short)")
        if self.storage_backend == "s3":
            for name in ("s3_access_key", "s3_secret_key"):
                if _blank(getattr(self, name)):
                    problems.append(f"{name.upper()} (missing or placeholder)")
        if self.argon2_profile == "min":
            problems.append("ARGON2_PROFILE (minimum-cost profile is not allowed in prod)")
        if not self.server_signing_key_path:
            problems.append("SERVER_SIGNING_KEY_PATH (missing)")
        if not _blank(self.telegram_bot_token) and _blank(self.telegram_webhook_secret):
            problems.append("TELEGRAM_WEBHOOK_SECRET (required when TELEGRAM_BOT_TOKEN is set)")
        if self.llm_enabled and self.llm_provider != "fake" and _blank(self.llm_api_key):
            problems.append("LLM_API_KEY (required when LLM_ENABLED with a real provider)")
        if self.sms_provider != "console" and _blank(self.sms_api_key):
            problems.append("SMS_API_KEY (required for a real SMS provider)")
        if problems:
            raise InsecureSettingsError("insecure prod settings: " + "; ".join(problems))
        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide settings (cached; override via FastAPI dependency in tests)."""
    return Settings()

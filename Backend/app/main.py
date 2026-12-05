"""FastAPI application factory and ASGI entry point (`app.main:app`)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.advocate.orgs import combined_roles
from app.ai.detect import DetectorHolder
from app.ai.llm import build_llm_gateway
from app.ai.ocr import TesseractOcrRunner
from app.ai.templates import verify_required_templates
from app.api_router import API_PREFIX, api_router
from app.auth.otp import ConsoleSmsProvider
from app.auth.router import dev_router
from app.channels.ussd import UssdCatalog
from app.circle.service import delete_circle_memberships
from app.core.errors import install_error_handlers
from app.core.health import build_checks
from app.core.health import router as health_router
from app.core.i18n import TemplateCatalog
from app.core.logging import configure_logging
from app.core.ratelimit import RateLimiter
from app.core.resources import create_resources
from app.core.security import install_security
from app.core.settings import Settings, get_settings
from app.db.session import create_engine as create_db_engine
from app.db.session import make_sessionmaker
from app.telegram.bot import create_bot, create_dispatcher
from app.telegram.linking import delete_links_for_user
from app.vault.crypto import load_signing_key
from app.verification.provider import build_verification_provider


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the app. Resources are opened in the lifespan and closed on shutdown."""
    cfg = settings or get_settings()
    configure_logging(cfg.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        resources = create_resources(cfg)
        app.state.resources = resources
        app.state.readiness_checks = build_checks(resources)
        app.state.rate_limiter = RateLimiter(resources.redis)
        app.state.sessionmaker = make_sessionmaker(resources.engine)
        analytics_engine = create_db_engine(cfg.database_url, role="zagol_analytics")
        app.state.analytics_sessionmaker = make_sessionmaker(analytics_engine)
        try:
            yield
        finally:
            await analytics_engine.dispose()
            bot = getattr(app.state, "telegram_bot", None)
            if bot is not None:
                await bot.session.close()
            await resources.aclose()

    app = FastAPI(
        title="Zagol API",
        version="0.1.0",
        description=(
            "Backend for the Zagol safety platform (SPOT, SEAL, STOP, SUPPORT). Errors are "
            "RFC 7807 `application/problem+json` with a stable `code`; clients localize by code."
        ),
        lifespan=lifespan,
        docs_url="/docs" if cfg.app_env != "prod" else None,
        redoc_url=None,
        openapi_url="/openapi.json" if cfg.app_env != "prod" else None,
    )
    app.state.templates = TemplateCatalog()
    app.state.ussd_catalog = UssdCatalog()
    verify_required_templates(app.state.templates)
    app.state.detector = DetectorHolder(cfg)  # lazy: loads lexicon + Stage 1 on first use
    app.state.llm = build_llm_gateway(cfg)
    app.state.ocr_runner = TesseractOcrRunner(cfg.tesseract_cmd)
    app.state.signing_key = load_signing_key(cfg)
    app.state.sms_provider = ConsoleSmsProvider()  # real providers arrive with S16
    app.state.verification_provider = build_verification_provider(cfg)
    app.state.role_resolver = combined_roles  # S12 trusted contacts + S13 org roles, super admin
    app.state.telegram_dp = create_dispatcher()
    app.state.telegram_bot = create_bot(cfg)
    app.state.deletion_hooks = [delete_links_for_user, delete_circle_memberships]
    # Routes resolve settings through this dependency; pin it to the config the app was built with.
    app.dependency_overrides[get_settings] = lambda: cfg
    install_error_handlers(app)
    install_security(app, cfg)
    app.include_router(health_router)
    app.include_router(api_router)
    if cfg.app_env != "prod":
        app.include_router(dev_router, prefix=API_PREFIX)
    return app


app = create_app()

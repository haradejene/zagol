"""arq worker entry point: `arq app.workers.main.WorkerSettings`.

Rule (ARCHITECTURE section 7, plan 000 S9): job payloads carry ids only, never content.
"""

from __future__ import annotations

from typing import Any, ClassVar

from arq import cron
from arq.connections import RedisSettings
from redis.asyncio import Redis

from app.circle.alerts import Channels, retry_failed_deliveries
from app.core.resources import make_s3_client
from app.core.settings import get_settings
from app.db.roles import MAINTENANCE_ROLE
from app.workers.retention import (
    sweep_alerts,
    sweep_audit_logs,
    sweep_community_messages,
    sweep_expired_otps,
    sweep_expired_sessions,
    sweep_id_images,
)


async def ping(ctx: dict[str, Any]) -> str:
    """Content-free liveness job used by smoke tests."""
    return "pong"


async def startup(ctx: dict[str, Any]) -> None:
    """Shared, content-free job context: settings, DB sessions, templates, delivery channels."""
    from app.auth.otp import ConsoleSmsProvider
    from app.core.i18n import TemplateCatalog
    from app.db.session import create_engine, make_sessionmaker
    from app.telegram.alerts import TelegramCircleAlertSender
    from app.telegram.bot import create_bot

    settings = get_settings()
    engine = create_engine(settings.database_url, role=settings.db_role or None)
    redis = Redis.from_url(settings.redis_url, socket_connect_timeout=2, socket_timeout=2)
    maintenance_engine = create_engine(
        settings.database_url,
        role=MAINTENANCE_ROLE if settings.db_role else None,
    )
    s3 = make_s3_client(settings)
    bot = create_bot(settings)
    ctx.update(
        settings=settings,
        engine=engine,
        redis=redis,
        sessionmaker=make_sessionmaker(engine),
        maintenance_engine=maintenance_engine,
        maintenance_sessionmaker=make_sessionmaker(maintenance_engine),
        s3=s3,
        templates=TemplateCatalog(),
        bot=bot,
        channels=Channels(
            telegram=TelegramCircleAlertSender(bot) if bot is not None else None,
            sms=ConsoleSmsProvider(),  # real providers arrive with S16
        ),
    )


async def shutdown(ctx: dict[str, Any]) -> None:
    if ctx.get("redis") is not None:
        await ctx["redis"].aclose()
    if ctx.get("bot") is not None:
        await ctx["bot"].session.close()
    if ctx.get("s3") is not None:
        ctx["s3"].close()
    if ctx.get("maintenance_engine") is not None:
        await ctx["maintenance_engine"].dispose()
    if ctx.get("engine") is not None:
        await ctx["engine"].dispose()


async def sweep_alerts_job(ctx: dict[str, Any]) -> int:
    return await sweep_alerts(ctx)


async def sweep_id_images_job(ctx: dict[str, Any]) -> int:
    return await sweep_id_images(ctx)


async def sweep_expired_sessions_job(ctx: dict[str, Any]) -> int:
    return await sweep_expired_sessions(ctx)


async def sweep_community_messages_job(ctx: dict[str, Any]) -> int:
    return await sweep_community_messages(ctx)


async def sweep_audit_logs_job(ctx: dict[str, Any]) -> int:
    return await sweep_audit_logs(ctx)


async def sweep_expired_otps_job(ctx: dict[str, Any]) -> int:
    return await sweep_expired_otps(ctx)


class WorkerSettings:
    """arq configuration. Content-free jobs and retention sweeps."""

    functions: ClassVar[list[Any]] = [ping, retry_failed_deliveries]
    cron_jobs: ClassVar[list[Any]] = [
        cron(sweep_expired_sessions_job, hour={2}, minute={30}),
        cron(sweep_community_messages_job, hour={4}, minute={30}),
        cron(sweep_alerts_job, hour={3}, minute={15}),
        cron(sweep_audit_logs_job, hour={4}, minute={0}),
        cron(sweep_expired_otps_job, minute={25}),
        cron(sweep_id_images_job, minute={10}),
    ]
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
    max_jobs = 10
    job_timeout = 60
    keep_result = 60
    health_check_interval = 10

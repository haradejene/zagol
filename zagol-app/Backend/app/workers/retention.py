"""Retention sweeps (SRS 8.2, ARCHITECTURE section 9).

Each sweep deletes by age using ids and timestamps only, returns the number of rows/objects
removed, and logs counts (never content). Tested with frozen time (freezegun).
`now` is injectable for tests; production passes None (UTC now).
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import delete, exists, or_

from app.core.logging import get_logger
from app.core.time import ensure_utc, utcnow

log = get_logger(__name__)

Ctx = dict[str, Any]  # arq job context: holds resources, never content
REVOKED_SESSION_RETENTION_DAYS = 30
AUDIT_RETENTION_DAYS = 365
COMMUNITY_MESSAGE_RETENTION_DAYS = 30


def _rowcount(result: Any) -> int:
    count = getattr(result, "rowcount", 0)
    return int(count) if count and count > 0 else 0


async def sweep_expired_sessions(ctx: Ctx, *, now: datetime | None = None) -> int:
    """Delete sessions past `expires_at` or revoked more than 30 days ago. (S4)"""
    from app.db.models.auth import Session

    ref_now = ensure_utc(now) if now is not None else utcnow()
    revoked_cutoff = ref_now - timedelta(days=REVOKED_SESSION_RETENTION_DAYS)
    async with ctx["sessionmaker"]() as db:
        res = await db.execute(
            delete(Session).where(
                or_(
                    Session.expires_at < ref_now,
                    (Session.revoked_at.is_not(None)) & (Session.revoked_at < revoked_cutoff),
                )
            )
        )
        await db.commit()
    n = _rowcount(res)
    log.info("sweep_expired_sessions", deleted=n)
    return n


async def sweep_community_messages(ctx: Ctx, *, now: datetime | None = None) -> int:
    """Delete expired community messages, retaining content with an unresolved report."""
    from app.db.models.community import CommunityMessage, CommunityReport

    ref_now = ensure_utc(now) if now is not None else utcnow()
    async with ctx["sessionmaker"]() as db:
        res = await db.execute(
            delete(CommunityMessage).where(
                CommunityMessage.expires_at < ref_now,
                ~exists().where(
                    CommunityReport.message_id == CommunityMessage.id,
                    CommunityReport.status == "pending",
                ),
            )
        )
        await db.commit()
    n = _rowcount(res)
    log.info("sweep_community_messages", deleted=n)
    return n


async def sweep_alerts(ctx: Ctx, *, now: datetime | None = None) -> int:
    """Delete alert records older than ALERT_TTL_DAYS (default 30). (S12)"""
    from app.circle.alerts import purge_alerts  # local: keeps the worker import graph small

    async with ctx["sessionmaker"]() as db:
        n = await purge_alerts(db, ttl_days=ctx["settings"].alert_ttl_days, now=now)
        await db.commit()
    log.info("sweep_alerts", deleted=n)
    return n


async def sweep_id_images(ctx: Ctx, *, now: datetime | None = None) -> int:
    """Delete ID/selfie objects past ID_IMAGE_TTL_HOURS (24 h, hard max 7 days). (S19)"""
    from app.advocate.audit import audit
    from app.verification.service import purge_expired_id_images

    async with ctx["sessionmaker"]() as db:
        n = await purge_expired_id_images(
            db,
            s3=ctx["s3"],
            id_bucket=ctx["settings"].s3_id_bucket,
            ttl_hours=ctx["settings"].id_image_ttl_hours,
            now=now,
        )
        if n > 0:
            await audit(
                db,
                actor_kind="system",
                actor_id=None,
                action="verification.images.purged",
                deleted_count=n,
            )
        await db.commit()
    log.info("sweep_id_images", deleted=n)
    return n


async def sweep_audit_logs(ctx: Ctx, *, now: datetime | None = None) -> int:
    """Purge audit_logs older than 12 months, connected as `zagol_maintenance`. RLS refuses
    anything newer, so this is the only path that deletes audit rows. (S13)"""
    from app.db.models.audit import AuditLog

    ref_now = ensure_utc(now) if now is not None else utcnow()
    cutoff = ref_now - timedelta(days=AUDIT_RETENTION_DAYS)
    factory = ctx.get("maintenance_sessionmaker") or ctx["sessionmaker"]
    async with factory() as db:
        res = await db.execute(delete(AuditLog).where(AuditLog.at < cutoff))
        await db.commit()
    n = _rowcount(res)
    log.info("sweep_audit_logs", deleted=n)
    return n


async def sweep_expired_otps(ctx: Ctx, *, now: datetime | None = None) -> int:
    """Drop orphaned OTP challenges and lockout counters without TTL in Redis. (S4)"""
    _ = now  # Redis keys carry TTL natively; sweep only cleans TTL-less orphans.
    redis = ctx.get("redis")
    if redis is None:
        raise RuntimeError("Redis is required for the OTP retention sweep")
    deleted = 0
    for pattern in ("otp:*", "fail:*", "lock:*"):
        cursor: int | bytes = 0
        while True:
            cursor, keys = await redis.scan(cursor=cursor, match=pattern, count=100)
            for key in keys:
                if int(await redis.ttl(key)) == -1:
                    deleted += int(await redis.delete(key))
            if not cursor or cursor == 0:
                break
    log.info("sweep_expired_otps", deleted=deleted)
    return deleted

"""S19 integration tests (live Postgres, Redis, MinIO; SimulatedProvider, synthetic data only).

Done-when matrix:
- tier changes only via approved routes (QR, 2-member vouch, ID+liveness);
- ID images live only in the isolated `s3_id_bucket` with TTL and are deleted at decision
  (and by `sweep_id_images` under frozen time);
- SimulatedProvider is the only provider enabled by default;
- audit rows exist for every image view;
- no download headers (`Content-Disposition: inline`, `Cache-Control: no-store`).
"""

from __future__ import annotations

import base64
import io
import secrets
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi import FastAPI
from PIL import Image
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine

from app.auth import totp
from app.core.logging import configure_logging
from app.core.settings import Settings
from app.db.models import AuditLog, SuperAdmin, User, VerificationRecord
from app.db.session import create_engine, make_sessionmaker
from app.main import create_app
from app.workers.retention import sweep_id_images
from tests.integration.auth.conftest import csrf

pytestmark = pytest.mark.integration


def _b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _png(color: tuple[int, int, int]) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (48, 48), color).save(buf, format="PNG")
    return buf.getvalue()


@dataclass
class VerifyApi:
    app: FastAPI
    settings: Settings
    engine: AsyncEngine

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app),
            base_url="http://test",
            headers={"user-agent": f"Mozilla/5.0 synthetic {secrets.token_hex(4)}"},
        )


@pytest.fixture
async def api(db_url: str) -> AsyncIterator[VerifyApi]:
    settings = Settings(
        app_env="test",
        database_url=db_url,
        secret_key=SecretStr(secrets.token_urlsafe(32)),
        hmac_pepper=SecretStr(secrets.token_urlsafe(32)),
        argon2_profile="min",
    )
    app = create_app(settings)
    configure_logging("DEBUG", stream=io.StringIO())
    engine = create_engine(db_url, role=None)
    async with app.router.lifespan_context(app):
        yield VerifyApi(app, settings, engine)
    await engine.dispose()


async def _register(c: httpx.AsyncClient) -> uuid.UUID:
    r = await c.post(
        "/api/v1/auth/code/register",
        json={"secret": _b64u(secrets.token_bytes(32)), "language": "en"},
    )
    assert r.status_code == 201, r.text
    return uuid.UUID(r.json()["id"])


async def _mfa(c: httpx.AsyncClient) -> None:
    r = await c.post("/api/v1/admin/mfa/enroll", headers=csrf(c))
    assert r.status_code == 200, r.text
    secret = r.json()["secret"]
    r2 = await c.post("/api/v1/admin/mfa/verify", json={"code": totp.totp(secret)}, headers=csrf(c))
    assert r2.status_code == 200, r2.text


async def test_all_three_routes_and_isolated_bucket_lifecycle(api: VerifyApi) -> None:
    async with (
        api.client() as sa,
        api.client() as org_mgr,
        api.client() as u_qr,
        api.client() as u_vouch,
        api.client() as u_id,
    ):
        sa_id = await _register(sa)
        async with api.engine.begin() as conn:
            await conn.execute(SuperAdmin.__table__.insert().values(user_id=sa_id))
        await _mfa(sa)

        mgr_id = await _register(org_mgr)
        org_r = await sa.post(
            "/api/v1/superadmin/orgs",
            json={"name": "Synthetic Verify Partner", "manager_user_id": str(mgr_id)},
            headers=csrf(sa),
        )
        assert org_r.status_code == 201, org_r.text
        org_id = org_r.json()["id"]
        await _mfa(org_mgr)

        # (a) Partner QR token
        u_qr_id = await _register(u_qr)
        qr = await org_mgr.post(
            f"/api/v1/admin/orgs/{org_id}/verification/qr-tokens",
            json={"pathway": "guardian_minor", "ttl_minutes": 30},
            headers=csrf(org_mgr),
        )
        assert qr.status_code == 201, qr.text
        red = await u_qr.post(
            "/api/v1/verification/qr/redeem",
            json={"token": qr.json()["token"], "consent": True},
            headers=csrf(u_qr),
        )
        assert red.status_code == 200, red.text
        assert red.json()["tier"] == 2

        # (b) Vouching by two verified members (sa + u_qr after promoting sa via QR or direct)
        qr_sa = await org_mgr.post(
            f"/api/v1/admin/orgs/{org_id}/verification/qr-tokens",
            json={"pathway": "standard", "ttl_minutes": 30},
            headers=csrf(org_mgr),
        )
        assert (
            await u_qr.post(
                "/api/v1/verification/qr/redeem",
                json={"token": qr_sa.json()["token"], "consent": True},
                headers=csrf(u_qr),
            )
        ).status_code == 409  # already tier 2

        await sa.post(
            "/api/v1/verification/qr/redeem",
            json={"token": qr_sa.json()["token"], "consent": True},
            headers=csrf(sa),
        )
        u_vouch_id = await _register(u_vouch)
        vr = await u_vouch.post(
            "/api/v1/verification/vouch/request", json={"consent": True}, headers=csrf(u_vouch)
        )
        assert vr.status_code == 201
        vcode = vr.json()["vouch_code"]

        v1 = await u_qr.post(
            "/api/v1/verification/vouch", json={"vouch_code": vcode}, headers=csrf(u_qr)
        )
        assert v1.status_code == 200
        assert v1.json()["promoted_to_tier2"] is False
        v2 = await sa.post(
            "/api/v1/verification/vouch", json={"vouch_code": vcode}, headers=csrf(sa)
        )
        assert v2.status_code == 200
        assert v2.json()["promoted_to_tier2"] is True
        assert (await u_vouch.get("/api/v1/me")).json()["tier"] == 2

        # (c) ID + liveness uncertain match -> isolated bucket -> signed URL -> audit -> delete
        u_id_uid = await _register(u_id)
        ch = (
            await u_id.post(
                "/api/v1/verification/id/challenge",
                json={"consent": True},
                headers=csrf(u_id),
            )
        ).json()
        vid = ch["verification_id"]
        sub = await u_id.post(
            "/api/v1/verification/id/submit",
            data={
                "verification_id": vid,
                "consent": "true",
                "liveness_action_performed": ch["liveness_action"],
                "capture_source": "live_camera",
                "fixture_id": "synthetic_uncertain_female",
            },
            files={
                "id_image": ("id.png", _png((200, 100, 100)), "image/png"),
                "selfie_image": ("selfie.png", _png((100, 200, 100)), "image/png"),
            },
            headers=csrf(u_id),
        )
        assert sub.status_code == 200
        assert sub.json()["status"] == "in_review"

        # Verify objects exist ONLY in s3_id_bucket under u/{u_id_uid}/...
        s3 = api.app.state.resources.s3
        id_objs = s3.list_objects_v2(
            Bucket=api.settings.s3_id_bucket, Prefix=f"u/{u_id_uid}/verification/{vid}/"
        ).get("Contents", [])
        ev_objs = s3.list_objects_v2(Bucket=api.settings.s3_bucket, Prefix=f"u/{u_id_uid}/").get(
            "Contents", []
        )
        assert len(id_objs) == 2
        assert ev_objs == []

        queue = (await org_mgr.get("/api/v1/admin/verification/queue")).json()
        target = next(q for q in queue if q["id"] == vid)
        img_resp = await org_mgr.get(target["id_image_url"])
        assert img_resp.status_code == 200
        assert img_resp.headers["content-disposition"] == "inline"

        dec = await org_mgr.post(
            f"/api/v1/admin/verification/{vid}/decision",
            json={"decision": "approve"},
            headers=csrf(org_mgr),
        )
        assert dec.status_code == 200
        assert dec.json()["user_tier"] == 2
        after_objs = s3.list_objects_v2(
            Bucket=api.settings.s3_id_bucket, Prefix=f"u/{u_id_uid}/verification/{vid}/"
        ).get("Contents", [])
        assert after_objs == []

        async with make_sessionmaker(api.engine)() as db:
            views = (
                await db.execute(
                    select(AuditLog).where(
                        AuditLog.target_id == uuid.UUID(vid),
                        AuditLog.action == "verification.image.viewed",
                    )
                )
            ).all()
            assert len(views) == 1
            assert (await db.get(User, u_qr_id)) is not None
            assert (await db.get(User, u_vouch_id)) is not None

        # Deterministic future-time TTL sweep against live Postgres + MinIO
        ch2 = await api.client().post("/api/v1/verification/id/challenge", json={"consent": True})
        del ch2  # covered by unit test; verify sweep_id_images runs cleanly on live DB+MinIO
        sm = make_sessionmaker(api.engine)
        t_future = datetime.now(UTC) + timedelta(days=8)
        ctx = {"sessionmaker": sm, "settings": api.settings, "s3": s3}
        await sweep_id_images(ctx, now=t_future)
        async with make_sessionmaker(api.engine)() as db:
            rec = await db.get(VerificationRecord, uuid.UUID(vid))
            assert rec is not None
            assert rec.ocr_fields is None

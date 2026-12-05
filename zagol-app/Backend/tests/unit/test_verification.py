"""S19 Tier 2 verification unit & route tests (SRS 4.3 FR-REG-5..11, FR-ADM-1..2, NFR-SEC-3).

Exercises all three routes (partner QR, 2-member vouching, ID+liveness with SimulatedProvider),
isolated bucket storage, ephemeral signed URLs (no download, audited every view), deletion at
decision and frozen-time TTL sweep, under-18 refusal, OCR-only gender check, revocation, and the
invariant that User.tier only changes via approved verification routes.
"""

# ruff: noqa: N803

from __future__ import annotations

import ast
import io
import json
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from botocore.exceptions import ClientError
from fastapi import FastAPI
from freezegun import freeze_time
from PIL import Image
from pydantic import SecretStr
from sqlalchemy.sql import Delete, Insert, Select, Update
from sqlalchemy.sql.elements import BinaryExpression, BooleanClauseList

from app.auth.deps import get_db, get_resources
from app.auth.rbac import Principal, Roles, optional_principal
from app.core.errors import ProblemError
from app.core.ratelimit import Decision
from app.core.resources import Resources
from app.core.settings import Settings
from app.core.time import utcnow
from app.db.models import (
    Consent,
    Organization,
    PartnerQrToken,
    Session,
    User,
    VerificationRecord,
    VerificationVouch,
)
from app.main import create_app
from app.verification.provider import SimulatedProvider, build_verification_provider
from app.verification.service import effective_ttl_hours, purge_expired_id_images
from app.workers.retention import sweep_id_images

T0 = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)


def _png_bytes(color: tuple[int, int, int] = (180, 120, 120), size: int = 48) -> bytes:
    buf = io.BytesIO()
    img = Image.new("RGB", (size, size), color)
    img.save(buf, format="PNG")
    return buf.getvalue()


class _AllowAllLimiter:
    async def hit(self, scope: str, key: str, *, limit: int, window_s: int) -> Decision:
        return Decision(True, limit, limit, 0)


class _S3Paginator:
    def __init__(self, s3: TimestampedInMemoryS3) -> None:
        self._s3 = s3

    def paginate(self, *, Bucket: str, Prefix: str = "") -> list[dict[str, Any]]:
        return [self._s3.list_objects_v2(Bucket=Bucket, Prefix=Prefix)]


class TimestampedInMemoryS3:
    """In-memory S3 double that tracks isolated buckets and `utcnow()` timestamps (freezegun)."""

    def __init__(self) -> None:
        self.buckets: dict[str, dict[str, tuple[bytes, datetime]]] = {}

    def put_object(self, *, Bucket: str, Key: str, Body: bytes, **_kw: Any) -> dict[str, Any]:
        self.buckets.setdefault(Bucket, {})[Key] = (bytes(Body), utcnow())
        return {"ETag": "synthetic"}

    def get_object(self, *, Bucket: str, Key: str) -> dict[str, Any]:
        bucket = self.buckets.get(Bucket, {})
        if Key not in bucket:
            raise ClientError({"Error": {"Code": "NoSuchKey", "Message": "missing"}}, "GetObject")
        return {"Body": io.BytesIO(bucket[Key][0])}

    def delete_objects(self, *, Bucket: str, Delete: dict[str, Any]) -> dict[str, Any]:
        bucket = self.buckets.get(Bucket, {})
        for obj in Delete.get("Objects", []):
            bucket.pop(obj["Key"], None)
        return {}

    def list_objects_v2(self, *, Bucket: str, Prefix: str = "") -> dict[str, Any]:
        bucket = self.buckets.get(Bucket, {})
        contents = [
            {"Key": k, "Size": len(body), "LastModified": ts}
            for k, (body, ts) in sorted(bucket.items())
            if k.startswith(Prefix)
        ]
        return {"Contents": contents, "IsTruncated": False}

    def get_paginator(self, name: str) -> _S3Paginator:
        assert name == "list_objects_v2"
        return _S3Paginator(self)

    def close(self) -> None:
        return None


@dataclass
class VerifyStore:
    users: dict[uuid.UUID, User] = field(default_factory=dict)
    orgs: dict[uuid.UUID, Organization] = field(default_factory=dict)
    consents: list[Consent] = field(default_factory=list)
    qr_tokens: dict[uuid.UUID, PartnerQrToken] = field(default_factory=dict)
    records: dict[uuid.UUID, VerificationRecord] = field(default_factory=dict)
    vouches: dict[uuid.UUID, VerificationVouch] = field(default_factory=dict)
    sessions: list[Session] = field(default_factory=list)
    audits: list[dict[str, Any]] = field(default_factory=list)


def _extract_eq(expr: Any, out: dict[str, Any]) -> None:
    if isinstance(expr, BinaryExpression):
        left, right = expr.left, expr.right
        col = getattr(left, "name", None)
        val = getattr(right, "value", None)
        if col is not None and hasattr(right, "value"):
            out[col] = val
    elif isinstance(expr, BooleanClauseList):
        for cl in expr.clauses:
            _extract_eq(cl, out)


class _ScalarResult:
    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def all(self) -> list[Any]:
        return list(self._rows)

    def scalars(self) -> list[Any]:
        return list(self._rows)

    def first(self) -> Any:
        return self._rows[0] if self._rows else None

    def scalar_one_or_none(self) -> Any:
        return self._rows[0] if self._rows else None

    def __iter__(self) -> Any:
        return iter(self._rows)


class FakeVerifySession:
    """Minimal AsyncSession double covering the ORM queries of app/verification/*."""

    def __init__(self, store: VerifyStore) -> None:
        self.store = store

    def _table_map(self, model: Any) -> dict[uuid.UUID, Any] | None:
        if model is User:
            return self.store.users
        if model is Organization:
            return self.store.orgs
        if model is PartnerQrToken:
            return self.store.qr_tokens
        if model is VerificationRecord:
            return self.store.records
        if model is VerificationVouch:
            return self.store.vouches
        return None

    async def get(self, model: Any, pk: uuid.UUID, **_kw: Any) -> Any:
        tbl = self._table_map(model)
        return tbl.get(pk) if tbl is not None else None

    def add(self, obj: Any) -> None:
        now = utcnow()
        if getattr(obj, "id", None) is None:
            obj.id = uuid.uuid4()
        if hasattr(obj, "created_at") and getattr(obj, "created_at", None) is None:
            obj.created_at = now
        if isinstance(obj, Consent):
            self.store.consents.append(obj)
        elif isinstance(obj, PartnerQrToken):
            self.store.qr_tokens[obj.id] = obj
        elif isinstance(obj, VerificationRecord):
            self.store.records[obj.id] = obj
        elif isinstance(obj, VerificationVouch):
            self.store.vouches[obj.id] = obj
        elif isinstance(obj, User):
            self.store.users[obj.id] = obj
        elif isinstance(obj, Organization):
            self.store.orgs[obj.id] = obj

    async def flush(self) -> None:
        return None

    async def commit(self) -> None:
        return None

    async def rollback(self) -> None:
        return None

    async def execute(self, stmt: Any) -> Any:
        if isinstance(stmt, Insert) and stmt.table.name == "audit_logs":
            params = stmt.compile().params
            self.store.audits.append(
                {
                    "id": params.get("id"),
                    "actor_kind": params.get("actor_kind"),
                    "actor_id": params.get("actor_id"),
                    "action": params.get("action"),
                    "target_kind": params.get("target_kind"),
                    "target_id": params.get("target_id"),
                    "meta": params.get("meta", {}),
                }
            )
            return _ScalarResult([])

        if isinstance(stmt, Select):
            return _ScalarResult(self._run_select(stmt))

        if isinstance(stmt, Update):
            self._run_update(stmt)
            return _ScalarResult([])

        if isinstance(stmt, Delete):
            return _ScalarResult([])

        return _ScalarResult([])

    def _run_select(self, stmt: Select[Any]) -> list[Any]:
        col_descs = stmt.column_descriptions
        entity = col_descs[0]["entity"] if col_descs else None
        eq: dict[str, Any] = {}
        for crit in stmt._where_criteria:
            _extract_eq(crit, eq)

        # `select(Consent.purpose).where(...)`
        if len(col_descs) == 1 and col_descs[0]["name"] == "purpose":
            return [
                c.purpose
                for c in self.store.consents
                if c.user_id == eq.get("user_id") and c.state == eq.get("state")
            ]

        # `select(func.count()).select_from(VerificationVouch).where(verification_id=...)`
        if "count" in str(stmt).lower() and "verification_vouches" in str(stmt):
            vid = eq.get("verification_id")
            return [sum(1 for v in self.store.vouches.values() if v.verification_id == vid)]

        if entity is PartnerQrToken:
            return [
                t
                for t in self.store.qr_tokens.values()
                if ("token_hash" not in eq or t.token_hash == eq["token_hash"])
            ]

        if entity is VerificationVouch:
            return [
                v
                for v in self.store.vouches.values()
                if ("verification_id" not in eq or v.verification_id == eq["verification_id"])
                and ("voucher_user_id" not in eq or v.voucher_user_id == eq["voucher_user_id"])
            ]

        if entity is VerificationRecord:
            now = utcnow()
            rows = list(self.store.records.values())
            if "vouch_code_hash" in eq:
                rows = [r for r in rows if r.vouch_code_hash == eq["vouch_code_hash"]]
            if "user_id" in eq:
                rows = [r for r in rows if r.user_id == eq["user_id"]]
            if "status" in eq:
                rows = [r for r in rows if r.status == eq["status"]]
            if "images_expires_at >" in str(stmt):
                rows = [
                    r for r in rows if r.images_expires_at is not None and r.images_expires_at > now
                ]
            if "images_expires_at <=" in str(stmt) or "created_at <=" in str(stmt):
                params = stmt.compile().params
                exp_cutoff = params.get("images_expires_at_1", now)
                created_cutoff = params.get("created_at_1", now)
                rows = [
                    r
                    for r in rows
                    if (r.images_expires_at is not None and r.images_expires_at <= exp_cutoff)
                    or (
                        (r.id_image_key is not None or r.selfie_image_key is not None)
                        and r.created_at <= created_cutoff
                    )
                ]
            return rows

        return []

    def _run_update(self, stmt: Update) -> None:
        tbl_name = stmt.table.name
        vals = {
            k.name if hasattr(k, "name") else str(k): v.value if hasattr(v, "value") else v
            for k, v in stmt._values.items()
        }  # type: ignore[union-attr]
        eq: dict[str, Any] = {}
        for crit in stmt._where_criteria:
            _extract_eq(crit, eq)
        if tbl_name == "verification_records":
            for r in self.store.records.values():
                if "user_id" in eq and r.user_id != eq["user_id"]:
                    continue
                if "route" in eq and r.route != eq["route"]:
                    continue
                if "status" in eq and r.status != eq["status"]:
                    continue
                if "expires_at <=" in str(stmt) and (
                    r.expires_at is None or r.expires_at > utcnow()
                ):
                    continue
                for k, v in vals.items():
                    setattr(r, k, v)
        elif tbl_name == "sessions":
            for s in self.store.sessions:
                if s.user_id == eq.get("user_id") and s.revoked_at is None:
                    for k, v in vals.items():
                        setattr(s, k, v)

    async def scalars(self, stmt: Any) -> _ScalarResult:
        return _ScalarResult(self._run_select(stmt))

    async def scalar(self, stmt: Any) -> Any:
        rows = self._run_select(stmt)
        return rows[0] if rows else None


class _FakeSessionMaker:
    def __init__(self, store: VerifyStore) -> None:
        self._store = store

    def __call__(self) -> _FakeSessionCtx:
        return _FakeSessionCtx(self._store)


class _FakeSessionCtx:
    def __init__(self, store: VerifyStore) -> None:
        self._session = FakeVerifySession(store)

    async def __aenter__(self) -> FakeVerifySession:
        return self._session

    async def __aexit__(self, *_exc: object) -> None:
        return None


def _make_test_app(
    *, id_image_ttl_hours: int = 24
) -> tuple[FastAPI, Settings, VerifyStore, TimestampedInMemoryS3, dict[str, Principal | None]]:
    cfg = Settings(
        app_env="test",
        secret_key=SecretStr("test-secret-key-at-least-32-bytes-long"),
        hmac_pepper=SecretStr("test-pepper-at-least-32-bytes-long!!"),
        id_image_ttl_hours=id_image_ttl_hours,
        verification_signed_url_ttl_s=60,
    )
    app = create_app(cfg)
    app.state.rate_limiter = _AllowAllLimiter()
    store = VerifyStore()
    s3 = TimestampedInMemoryS3()
    active: dict[str, Principal | None] = {"principal": None}

    async def _db_override() -> Any:
        yield FakeVerifySession(store)

    def _resources_override() -> Resources:
        return Resources(
            engine=None,  # type: ignore[arg-type]
            redis=None,  # type: ignore[arg-type]
            s3=s3,  # type: ignore[arg-type]
            bucket=cfg.s3_bucket,
        )

    async def _principal_override() -> Principal | None:
        p = active["principal"]
        if p is None:
            return None
        # Mirror real optional_principal: read live User.tier from DB store!
        u = store.users.get(p.user_id)
        tier = u.tier if u is not None else p.tier
        return Principal(
            user_id=p.user_id,
            session_id=p.session_id,
            tier=tier,
            language=p.language,
            mfa_verified_at=p.mfa_verified_at,
            roles=p.roles,
        )

    app.dependency_overrides[get_db] = _db_override
    app.dependency_overrides[get_resources] = _resources_override
    app.dependency_overrides[optional_principal] = _principal_override
    return app, cfg, store, s3, active


def _add_user(store: VerifyStore, *, tier: int = 1) -> User:
    u = User(
        id=uuid.uuid4(),
        pseudonym=f"Zagol-{uuid.uuid4().hex[:6]}",
        tier=tier,
        language="en",
        status="active",
    )
    store.users[u.id] = u
    return u


def _principal(
    user: User,
    *,
    org_roles: dict[uuid.UUID, Any] | None = None,
    super_admin: bool = False,
    mfa_verified: bool = False,
) -> Principal:
    return Principal(
        user_id=user.id,
        session_id=uuid.uuid4(),
        tier=user.tier,
        language=user.language,
        mfa_verified_at=utcnow() if mfa_verified else None,
        roles=Roles(org_roles=org_roles or {}, super_admin=super_admin),
    )


# ---------------------------------------------------------------- provider & invariant tests


def test_simulated_provider_is_default_and_explicitly_simulated() -> None:
    cfg = Settings(app_env="test")
    assert cfg.verification_provider == "simulated"
    provider = build_verification_provider(cfg)
    assert isinstance(provider, SimulatedProvider)
    assert provider.is_simulated is True
    assert provider.name == "simulated"
    assert "simulated" in (SimulatedProvider.__doc__ or "").lower()
    assert "never inferred from a face" in (SimulatedProvider.__doc__ or "").lower()


def test_simulated_provider_requires_synthetic_flag(tmp_path: Path) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"synthetic": False, "default_fixture": "x", "fixtures": {}}))
    with pytest.raises(ValueError, match="synthetic=true"):
        SimulatedProvider(fixtures_path=bad)


def test_ttl_capped_at_7_days() -> None:
    assert effective_ttl_hours(24) == 24
    assert effective_ttl_hours(168) == 168
    assert effective_ttl_hours(500) == 168
    assert Settings(app_env="test", id_image_ttl_hours=168).id_image_ttl_hours == 168
    with pytest.raises(ValueError, match="less than or equal to 168"):
        Settings(app_env="test", id_image_ttl_hours=169)


def test_tier_changes_only_via_approved_verification_routes() -> None:
    """AST check: no other module mutates User.tier outside creation & verification."""
    app_root = Path(__file__).resolve().parents[2] / "app"
    tier_writers: list[str] = []
    for py in app_root.rglob("*.py"):
        rel = py.relative_to(app_root).as_posix()
        tree = ast.parse(py.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                for tgt in node.targets:
                    if isinstance(tgt, ast.Attribute) and tgt.attr == "tier":
                        tier_writers.append(f"{rel}:{node.lineno}")
            elif (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "User"
            ):
                for kw in node.keywords:
                    if kw.arg == "tier":
                        tier_writers.append(f"{rel}:{node.lineno}")

    allowed = {
        "auth/service.py",  # initial tier=1 on registration
        "verification/service.py",  # approved Tier 2 promotion & admin revocation
    }
    offenders = [w for w in tier_writers if w.split(":", 1)[0] not in allowed]
    assert offenders == [], f"Unexpected tier writes: {offenders}"


async def test_patch_me_cannot_change_tier() -> None:
    app, _, store, _, active = _make_test_app()
    u = _add_user(store, tier=1)
    active["principal"] = _principal(u)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as c:
        r = await c.patch("/api/v1/me", json={"tier": 2})
        assert r.status_code == 422
    assert store.users[u.id].tier == 1


# ---------------------------------------------------------------- route (a): partner QR


async def test_partner_qr_create_and_redeem_promotes_to_tier2() -> None:
    app, cfg, store, _, active = _make_test_app()
    org = Organization(id=uuid.uuid4(), name="Synthetic Partner Org", status="active")
    store.orgs[org.id] = org
    advocate = _add_user(store, tier=1)
    survivor = _add_user(store, tier=1)
    other = _add_user(store, tier=1)

    # Non-member cannot create QR token
    active["principal"] = _principal(survivor)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as c:
        r_forbid = await c.post(
            f"/api/v1/admin/orgs/{org.id}/verification/qr-tokens",
            json={"pathway": "guardian_minor", "ttl_minutes": 30},
        )
        assert r_forbid.status_code == 403

        # Org member (with fresh MFA) creates one-time QR token
        active["principal"] = _principal(
            advocate, org_roles={org.id: "advocate"}, mfa_verified=True
        )
        r_qr = await c.post(
            f"/api/v1/admin/orgs/{org.id}/verification/qr-tokens",
            json={"pathway": "guardian_minor", "ttl_minutes": 30},
        )
        assert r_qr.status_code == 201, r_qr.text
        token = r_qr.json()["token"]
        assert r_qr.json()["pathway"] == "guardian_minor"

        # Survivor redeems QR token -> becomes Tier 2
        active["principal"] = _principal(survivor)
        r_redeem = await c.post(
            "/api/v1/verification/qr/redeem",
            json={"token": token, "consent": True},
        )
        assert r_redeem.status_code == 200, r_redeem.text
        assert r_redeem.json()["tier"] == 2
        assert r_redeem.json()["pathway"] == "guardian_minor"
        assert store.users[survivor.id].tier == 2

        # One-time: second user cannot redeem the same token
        active["principal"] = _principal(other)
        r_reuse = await c.post(
            "/api/v1/verification/qr/redeem",
            json={"token": token, "consent": True},
        )
        assert r_reuse.status_code == 400
        assert store.users[other.id].tier == 1

    # Expired token fails (tested with frozen time)
    from app.auth.tokens import secret_key_bytes
    from app.verification import service as ver_svc

    with freeze_time(T0) as frozen:
        async with _FakeSessionMaker(store)() as db:
            issued = await ver_svc.create_partner_qr_token(
                db,
                org_id=org.id,
                created_by=advocate.id,
                pathway="standard",
                ttl_minutes=10,
                secret_key=secret_key_bytes(cfg),
            )
            frozen.tick(delta=timedelta(minutes=11))
            with pytest.raises(ProblemError, match="invalid_or_expired_qr_token"):
                await ver_svc.redeem_qr_token(
                    db,
                    user_id=other.id,
                    raw_token=issued.raw_token,
                    secret_key=secret_key_bytes(cfg),
                )
            assert store.users[other.id].tier == 1

    actions = [a["action"] for a in store.audits]
    assert "verification.qr.created" in actions
    assert "verification.qr.redeemed" in actions


# ---------------------------------------------------------------- route (b): vouching


async def test_vouching_requires_two_distinct_verified_members() -> None:
    app, _, store, _, active = _make_test_app()
    subject = _add_user(store, tier=1)
    tier1_peer = _add_user(store, tier=1)
    v1 = _add_user(store, tier=2)
    v2 = _add_user(store, tier=2)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as c:
        active["principal"] = _principal(subject)
        r_req = await c.post("/api/v1/verification/vouch/request", json={"consent": True})
        assert r_req.status_code == 201, r_req.text
        code = r_req.json()["vouch_code"]

        # Tier 1 user cannot vouch
        active["principal"] = _principal(tier1_peer)
        r_t1 = await c.post("/api/v1/verification/vouch", json={"vouch_code": code})
        assert r_t1.status_code == 403
        assert r_t1.json()["code"] == "verification_required"

        # Self-vouch forbidden even if Tier 2 check bypassed (cannot vouch own code)
        # First verified member vouches -> stays Tier 1 (1/2)
        active["principal"] = _principal(v1)
        r_v1 = await c.post("/api/v1/verification/vouch", json={"vouch_code": code})
        assert r_v1.status_code == 200
        assert r_v1.json()["vouches_received"] == 1
        assert r_v1.json()["promoted_to_tier2"] is False
        assert store.users[subject.id].tier == 1

        # Same verified member cannot vouch twice
        r_dup = await c.post("/api/v1/verification/vouch", json={"vouch_code": code})
        assert r_dup.status_code == 409
        assert r_dup.json()["code"] == "already_vouched"
        assert store.users[subject.id].tier == 1

        # Second distinct verified member vouches -> promoted to Tier 2 (2/2)
        active["principal"] = _principal(v2)
        r_v2 = await c.post("/api/v1/verification/vouch", json={"vouch_code": code})
        assert r_v2.status_code == 200
        assert r_v2.json()["vouches_received"] == 2
        assert r_v2.json()["promoted_to_tier2"] is True
        assert store.users[subject.id].tier == 2


# ---------------------------------------------------------------- route (c): ID + liveness + queue


async def test_id_liveness_clear_match_auto_approves_and_keeps_no_images() -> None:
    app, cfg, store, s3, active = _make_test_app()
    u = _add_user(store, tier=1)
    active["principal"] = _principal(u)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as c:
        info = (await c.get("/api/v1/verification/consent-info")).json()
        assert info["simulated"] is True
        assert info["provider_name"] == "simulated"
        assert "never infers gender" in info["gender_policy"].lower()

        ch = await c.post("/api/v1/verification/id/challenge", json={"consent": True})
        assert ch.status_code == 201
        vid = ch.json()["verification_id"]
        action = ch.json()["liveness_action"]
        assert ch.json()["simulated"] is True

        sub = await c.post(
            "/api/v1/verification/id/submit",
            data={
                "verification_id": vid,
                "consent": "true",
                "liveness_action_performed": action,
                "capture_source": "live_camera",
                "fixture_id": "synthetic_clear_female",
            },
            files={
                "id_image": ("id.png", _png_bytes((200, 100, 100)), "image/png"),
                "selfie_image": ("selfie.png", _png_bytes((100, 200, 100)), "image/png"),
            },
        )
        assert sub.status_code == 200, sub.text
        body = sub.json()
        assert body["status"] == "approved"
        assert body["tier"] == 2
        assert body["simulated"] is True
        assert body["images_stored"] is False
        assert body["images_deleted_at"] is not None
        assert store.users[u.id].tier == 2
        assert s3.buckets.get(cfg.s3_id_bucket, {}) == {}
        assert s3.buckets.get(cfg.s3_bucket, {}) == {}


@pytest.mark.parametrize(
    ("fixture_id", "capture_source", "expected_reason"),
    [
        ("synthetic_minor_female", "live_camera", "minor_use_partner_path"),
        ("synthetic_male_sex_field", "live_camera", "sex_field_not_female"),
        ("synthetic_prerecorded_selfie", "live_camera", "prerecorded_selfie_rejected"),
        ("synthetic_clear_female", "gallery", "prerecorded_selfie_rejected"),
        ("synthetic_low_match_female", "live_camera", "low_match_score"),
    ],
)
async def test_id_liveness_rejections_store_no_images_and_keep_tier1(
    fixture_id: str, capture_source: str, expected_reason: str
) -> None:
    app, cfg, store, s3, active = _make_test_app()
    u = _add_user(store, tier=1)
    active["principal"] = _principal(u)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as c:
        ch = (await c.post("/api/v1/verification/id/challenge", json={"consent": True})).json()
        r = await c.post(
            "/api/v1/verification/id/submit",
            data={
                "verification_id": ch["verification_id"],
                "consent": "true",
                "liveness_action_performed": ch["liveness_action"],
                "capture_source": capture_source,
                "fixture_id": fixture_id,
            },
            files={
                "id_image": ("id.png", _png_bytes((200, 100, 100)), "image/png"),
                "selfie_image": ("selfie.png", _png_bytes((100, 200, 100)), "image/png"),
            },
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["status"] == "rejected"
        assert body["reason_code"] == expected_reason
        assert body["retry_guidance"]
        assert body["tier"] == 1
        assert body["images_stored"] is False
        assert store.users[u.id].tier == 1
        assert s3.buckets.get(cfg.s3_id_bucket, {}) == {}
        assert store.records[uuid.UUID(ch["verification_id"])].ocr_fields is None


async def test_admin_queue_signed_urls_audited_views_and_deletion_at_decision() -> None:
    app, cfg, store, s3, active = _make_test_app()
    u = _add_user(store, tier=1)
    admin = _add_user(store, tier=1)
    other_admin = _add_user(store, tier=1)
    org = Organization(id=uuid.uuid4(), name="Admin Org", status="active")
    store.orgs[org.id] = org

    id_raw = _png_bytes((210, 120, 120))
    selfie_raw = _png_bytes((120, 210, 120))

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as c:
        active["principal"] = _principal(u)
        ch = (await c.post("/api/v1/verification/id/challenge", json={"consent": True})).json()
        vid = ch["verification_id"]
        sub = await c.post(
            "/api/v1/verification/id/submit",
            data={
                "verification_id": vid,
                "consent": "true",
                "liveness_action_performed": ch["liveness_action"],
                "capture_source": "live_camera",
                "fixture_id": "synthetic_uncertain_female",
            },
            files={
                "id_image": ("id.png", id_raw, "image/png"),
                "selfie_image": ("selfie.png", selfie_raw, "image/png"),
            },
        )
        assert sub.status_code == 200
        assert sub.json()["status"] == "in_review"
        assert sub.json()["images_stored"] is True
        assert store.users[u.id].tier == 1  # still Tier 1 while in review

        # Images are ONLY in the isolated ID bucket and are encrypted (not raw PNGs)
        assert s3.buckets.get(cfg.s3_bucket, {}) == {}
        id_bucket_objs = s3.buckets.get(cfg.s3_id_bucket, {})
        assert len(id_bucket_objs) == 2
        for key, (stored_bytes, _) in id_bucket_objs.items():
            assert key.startswith(f"u/{u.id}/verification/{vid}/")
            assert not stored_bytes.startswith(b"\x89PNG")

        # Admin without MFA is rejected
        active["principal"] = _principal(admin, org_roles={org.id: "manager"}, mfa_verified=False)
        assert (await c.get("/api/v1/admin/verification/queue")).status_code == 403

        # Admin with MFA sees queue with OCR fields and ephemeral signed URLs
        active["principal"] = _principal(admin, org_roles={org.id: "manager"}, mfa_verified=True)
        q_resp = await c.get("/api/v1/admin/verification/queue")
        assert q_resp.status_code == 200, q_resp.text
        items = q_resp.json()
        assert len(items) == 1
        item = items[0]
        assert item["ocr_fields"]["sex"] == "F"
        assert item["match_score"] == pytest.approx(0.72)
        assert item["simulated"] is True
        id_url = item["id_image_url"]
        selfie_url = item["selfie_image_url"]
        assert id_url
        assert selfie_url

        # Viewing each image returns inline PNG with no-download headers and writes audit row
        v_id = await c.get(id_url)
        assert v_id.status_code == 200
        assert v_id.headers["content-type"] == "image/png"
        assert v_id.headers["content-disposition"] == "inline"
        assert "no-store" in v_id.headers["cache-control"]
        assert v_id.headers["x-content-type-options"] == "nosniff"
        assert v_id.headers["x-download-options"] == "noopen"
        assert v_id.content.startswith(b"\x89PNG")

        v_selfie = await c.get(selfie_url)
        assert v_selfie.status_code == 200
        # Viewing again writes another audit row
        assert (await c.get(id_url)).status_code == 200

        view_audits = [a for a in store.audits if a["action"] == "verification.image.viewed"]
        assert len(view_audits) == 3
        assert [a["meta"]["image_kind"] for a in view_audits] == ["id", "selfie", "id"]
        assert all(a["actor_id"] == admin.id for a in view_audits)

        # Tampered signature fails
        assert (await c.get(id_url + "x")).status_code == 403

        # Another admin cannot reuse first admin's viewer-bound signed URL
        active["principal"] = _principal(other_admin, super_admin=True, mfa_verified=True)
        assert (await c.get(id_url)).status_code == 403

        # Expired signed URL fails after TTL (checked via service + frozen time)
        from urllib.parse import parse_qs, urlparse

        from app.auth.tokens import secret_key_bytes
        from app.verification import service as ver_svc

        parsed = urlparse(id_url)
        qs = parse_qs(parsed.query)
        exp_ts = int(qs["exp"][0])
        sig = qs["sig"][0]
        with freeze_time(datetime.fromtimestamp(exp_ts + 5, tz=UTC)):
            async with _FakeSessionMaker(store)() as db:
                with pytest.raises(ProblemError, match="invalid_or_expired_signature"):
                    await ver_svc.load_signed_review_image(
                        db,
                        verification_id=uuid.UUID(vid),
                        kind="id",
                        viewer_id=admin.id,
                        exp_ts=exp_ts,
                        sig=sig,
                        s3=s3,  # type: ignore[arg-type]
                        settings=cfg,
                        secret_key=secret_key_bytes(cfg),
                    )

        # Fresh URL works, then admin approves -> Tier 2 + images deleted at decision
        active["principal"] = _principal(admin, org_roles={org.id: "manager"}, mfa_verified=True)
        fresh_item = (await c.get(f"/api/v1/admin/verification/{vid}")).json()
        fresh_url = fresh_item["id_image_url"]
        assert (await c.get(fresh_url)).status_code == 200

        dec = await c.post(
            f"/api/v1/admin/verification/{vid}/decision",
            json={"decision": "approve"},
        )
        assert dec.status_code == 200, dec.text
        assert dec.json()["status"] == "approved"
        assert dec.json()["user_tier"] == 2
        assert store.users[u.id].tier == 2
        assert s3.buckets.get(cfg.s3_id_bucket, {}) == {}

        rec = store.records[uuid.UUID(vid)]
        assert rec.id_image_key is None
        assert rec.selfie_image_key is None
        assert rec.ocr_fields is None
        assert rec.images_deleted_at is not None

        # After decision, signed URLs are no longer available (visible only during review)
        assert (await c.get(fresh_url)).status_code == 410


async def test_id_images_ttl_sweep_with_frozen_time_and_revocation() -> None:
    app, cfg, store, s3, active = _make_test_app(id_image_ttl_hours=24)
    u = _add_user(store, tier=1)
    sa = _add_user(store, tier=1)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as c:
        active["principal"] = _principal(u)
        ch = (await c.post("/api/v1/verification/id/challenge", json={"consent": True})).json()
        vid = uuid.UUID(ch["verification_id"])
        await c.post(
            "/api/v1/verification/id/submit",
            data={
                "verification_id": str(vid),
                "consent": "true",
                "liveness_action_performed": ch["liveness_action"],
                "capture_source": "live_camera",
                "fixture_id": "synthetic_uncertain_female",
            },
            files={
                "id_image": ("id.png", _png_bytes((210, 120, 120)), "image/png"),
                "selfie_image": ("selfie.png", _png_bytes((120, 210, 120)), "image/png"),
            },
        )
        assert len(s3.buckets.get(cfg.s3_id_bucket, {})) == 2

        # Align record & S3 object timestamps to T0, then verify frozen-time sweep
        rec = store.records[vid]
        rec.created_at = T0
        rec.images_expires_at = T0 + timedelta(hours=24)
        for k, (body, _) in list(s3.buckets[cfg.s3_id_bucket].items()):
            s3.buckets[cfg.s3_id_bucket][k] = (body, T0)

        ctx = {
            "sessionmaker": _FakeSessionMaker(store),
            "settings": cfg,
            "s3": s3,
        }
        with freeze_time(T0) as frozen:
            # Before 24h TTL: nothing deleted
            frozen.tick(delta=timedelta(hours=23))
            assert await sweep_id_images(ctx) == 0
            assert len(s3.buckets.get(cfg.s3_id_bucket, {})) == 2

            # Past 24h TTL: sweep deletes both objects and expires record
            frozen.tick(delta=timedelta(hours=1, minutes=5))
            assert await sweep_id_images(ctx) == 2
            assert s3.buckets.get(cfg.s3_id_bucket, {}) == {}
            assert store.records[vid].status == "expired"
            assert store.records[vid].ocr_fields is None
            assert store.records[vid].images_deleted_at is not None

            # Hard max 7 days cap even if ttl_hours > 168 is passed directly
            orphan_key = f"u/{u.id}/verification/{uuid.uuid4()}/id.png"
            s3.put_object(Bucket=cfg.s3_id_bucket, Key=orphan_key, Body=b"ct")
            frozen.tick(delta=timedelta(days=7, minutes=1))
            async with _FakeSessionMaker(store)() as db:
                purged = await purge_expired_id_images(
                    db,
                    s3=s3,
                    id_bucket=cfg.s3_id_bucket,
                    ttl_hours=999,  # type: ignore[arg-type]
                )
            assert purged == 1
            assert s3.buckets.get(cfg.s3_id_bucket, {}) == {}

        # Admin revocation (FR-REG-10)
        u2 = _add_user(store, tier=2)
        active["principal"] = _principal(sa, super_admin=True, mfa_verified=True)
        rev = await c.post(
            f"/api/v1/admin/verification/users/{u2.id}/revoke",
            json={"reason_code": "community_abuse_report", "suspend_account": True},
        )
        assert rev.status_code == 200
        assert rev.json()["tier"] == 1
        assert rev.json()["account_status"] == "suspended"
        assert store.users[u2.id].tier == 1
        assert store.users[u2.id].status == "suspended"

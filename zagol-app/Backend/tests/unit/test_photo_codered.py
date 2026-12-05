"""S11: Photo Shield & Code Red tests (near-duplicate bit-flipped hashes, no image bytes,
under-18 refusal, group blocklist opt-in, takedown packs with fallback & followup logs).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy.sql import Delete, Select

from app.auth.deps import get_db
from app.auth.rbac import Principal, Roles, optional_principal
from app.core.ratelimit import Decision
from app.core.settings import Settings
from app.core.time import utcnow
from app.db.models.photo import GroupBlocklist, ProtectedHash, TakedownLog
from app.main import create_app


class _AllowAll:
    async def hit(self, scope: str, key: str, *, limit: int, window_s: int) -> Decision:
        return Decision(True, limit, limit, 0)


@dataclass
class _Res:
    rows: list[Any]

    def scalars(self) -> list[Any]:
        return list(self.rows)

    def scalar_one_or_none(self) -> Any:
        return self.rows[0] if self.rows else None


@dataclass
class _PhotoStore:
    hashes: dict[uuid.UUID, ProtectedHash] = field(default_factory=dict)
    blocklists: dict[bytes, GroupBlocklist] = field(default_factory=dict)
    takedowns: list[TakedownLog] = field(default_factory=list)


class _FakeDB:
    def __init__(self, store: _PhotoStore) -> None:
        self.store = store

    def add(self, obj: Any) -> None:
        if isinstance(obj, ProtectedHash):
            if obj.created_at is None:
                obj.created_at = utcnow()
            self.store.hashes[obj.id] = obj
        elif isinstance(obj, GroupBlocklist):
            self.store.blocklists[bytes(obj.telegram_chat_id_hash)] = obj
        elif isinstance(obj, TakedownLog):
            self.store.takedowns.append(obj)

    async def flush(self) -> None:
        return None

    async def scalar(self, stmt: Any) -> Any:
        res = await self.execute(stmt)
        return res.scalar_one_or_none()

    async def execute(self, stmt: Any) -> Any:
        if isinstance(stmt, Delete):
            hid = self._eq_val(stmt, "id")
            uid = self._eq_val(stmt, "user_id")
            if hid in self.store.hashes and self.store.hashes[hid].user_id == uid:
                del self.store.hashes[hid]
                return type("R", (), {"rowcount": 1})()
            return type("R", (), {"rowcount": 0})()

        if isinstance(stmt, Select):
            entity = next(iter(stmt.column_descriptions)).get("entity")
            if entity is ProtectedHash:
                uid = self._eq_val(stmt, "user_id")
                algo = self._eq_val(stmt, "algo")
                rows = [
                    h
                    for h in self.store.hashes.values()
                    if h.user_id == uid and (algo is None or h.algo == algo)
                ]
                return _Res(rows)
            if entity is GroupBlocklist:
                ch = self._eq_val(stmt, "telegram_chat_id_hash")
                b = self.store.blocklists.get(ch)
                return _Res([b] if b else [])
        return _Res([])

    @staticmethod
    def _eq_val(stmt: Any, col_name: str) -> Any:
        for crit in getattr(stmt, "_where_criteria", ()):
            stack = [crit]
            while stack:
                node = stack.pop()
                left = getattr(node, "left", None)
                right = getattr(node, "right", None)
                if getattr(left, "name", None) == col_name and hasattr(right, "value"):
                    return right.value
                stack.extend(getattr(node, "clauses", ()))
        return None


def _app(tmp_path: Any, *, principal_id: uuid.UUID | None = None) -> tuple[FastAPI, _PhotoStore]:
    store = _PhotoStore()
    uid = principal_id or uuid.uuid4()
    app = create_app(Settings(app_env="test", stage1_model_dir=str(tmp_path / "no_s1")))
    app.state.rate_limiter = _AllowAll()
    db = _FakeDB(store)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[optional_principal] = lambda: Principal(
        user_id=uid,
        session_id=uuid.uuid4(),
        tier=1,
        language="en",
        mfa_verified_at=None,
        roles=Roles(),
    )
    return app, store


async def _client(app: FastAPI) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


def _flip_bits_hex(hex_str: str, bits: int) -> str:
    val = int(hex_str, 16)
    for i in range(bits):
        val ^= 1 << i
    return f"{val:0{len(hex_str)}x}"


async def test_photo_hashes_near_duplicate_bit_flipped_match_and_delete(tmp_path: Any) -> None:
    app, store = _app(tmp_path)
    base_dhash = "0f1e2d3c4b5a6978"
    near_dup = _flip_bits_hex(base_dhash, 3)  # Hamming distance = 3
    far_hash = _flip_bits_hex(base_dhash, 20)  # Hamming distance = 20

    async with await _client(app) as c:
        r_reg = await c.post(
            "/api/v1/photo/hashes",
            json={"algo": "dhash", "hash_hex": base_dhash, "share_with_groups": True},
        )
        assert r_reg.status_code == 201
        hid = r_reg.json()["id"]

        r_list = await c.get("/api/v1/photo/hashes")
        assert len(r_list.json()) == 1

        r_near = await c.post(
            "/api/v1/photo/check",
            json={"algo": "dhash", "hash_hex": near_dup, "threshold": 8},
        )
        assert r_near.status_code == 200
        body = r_near.json()
        assert body["matched"] is True
        assert body["min_distance"] == 3
        assert body["best_similarity"] == pytest.approx(1.0 - 3 / 64, abs=1e-4)
        assert "stopncii" in body["stopncii_url"]
        assert "participate in hash matching" in body["honest_limits"]

        r_far = await c.post(
            "/api/v1/photo/check",
            json={"algo": "dhash", "hash_hex": far_hash, "threshold": 8},
        )
        assert r_far.json()["matched"] is False

        r_del = await c.delete(f"/api/v1/photo/hashes/{hid}")
        assert r_del.status_code == 204
        assert store.hashes == {}


async def test_hashshield_match_is_not_visible_to_another_user(tmp_path: Any) -> None:
    owner_id = uuid.uuid4()
    app, _store = _app(tmp_path, principal_id=owner_id)
    other_id = uuid.uuid4()
    async with await _client(app) as c:
        registered = await c.post(
            "/api/v1/photo/hashes",
            json={"algo": "dhash", "hash_hex": "0f1e2d3c4b5a6978"},
        )
        assert registered.status_code == 201
        hash_id = registered.json()["id"]

        app.dependency_overrides[optional_principal] = lambda: Principal(
            user_id=other_id,
            session_id=uuid.uuid4(),
            tier=1,
            language="en",
            mfa_verified_at=None,
            roles=Roles(),
        )
        checked = await c.post(
            "/api/v1/photo/check",
            json={"algo": "dhash", "hash_hex": "0f1e2d3c4b5a6978"},
        )
        listed = await c.get("/api/v1/photo/hashes")
        deleted = await c.delete(f"/api/v1/photo/hashes/{hash_id}")

    assert checked.status_code == 200
    assert checked.json()["matched"] is False
    assert checked.json()["matches"] == []
    assert listed.status_code == 200
    assert listed.json() == []
    assert deleted.status_code == 404


async def test_no_image_bytes_accepted_by_any_photo_endpoint(tmp_path: Any) -> None:
    app, _ = _app(tmp_path)
    png_header = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
    async with await _client(app) as c:
        r_mp = await c.post(
            "/api/v1/photo/hashes", files={"file": ("x.png", png_header, "image/png")}
        )
        r_raw = await c.post(
            "/api/v1/photo/check",
            content=png_header,
            headers={"content-type": "image/png"},
        )
        r_extra = await c.post(
            "/api/v1/photo/hashes",
            json={"algo": "dhash", "hash_hex": "0f1e2d3c4b5a6978", "image": "base64data"},
        )
    assert r_mp.status_code == 422
    assert r_raw.status_code == 422
    assert r_extra.status_code == 422


async def test_under_18_hard_refusal_returns_take_it_down_guidance(tmp_path: Any) -> None:
    app, store = _app(tmp_path)
    async with await _client(app) as c:
        r1 = await c.post(
            "/api/v1/photo/hashes",
            json={"algo": "dhash", "hash_hex": "0f1e2d3c4b5a6978", "under_18": True},
        )
        r2 = await c.post(
            "/api/v1/photo/check",
            json={"algo": "dhash", "hash_hex": "0f1e2d3c4b5a6978", "under_18": True},
        )
    for r in (r1, r2):
        assert r.status_code == 403
        body = r.json()
        assert body["code"] == "minors_not_processed"
        assert "takeitdown" in body["take_it_down_url"]
    assert store.hashes == {}


async def test_group_blocklist_opt_in(tmp_path: Any) -> None:
    app, store = _app(tmp_path)
    async with await _client(app) as c:
        r1 = await c.post(
            "/api/v1/photo/group-blocklist",
            json={"telegram_chat_id": -100123456, "enabled": True},
        )
        assert r1.status_code == 200
        assert r1.json()["enabled"] is True
        r2 = await c.post(
            "/api/v1/photo/group-blocklist",
            json={"telegram_chat_id": -100123456, "enabled": False},
        )
        assert r2.json()["enabled"] is False
    assert len(store.blocklists) == 1


@pytest.mark.parametrize("lang", ["en", "am", "om", "ti"])
async def test_codered_steps_and_takedown_pack_per_platform_and_lang(
    tmp_path: Any, lang: str
) -> None:
    app, store = _app(tmp_path)
    async with await _client(app) as c:
        r_steps = await c.get(f"/api/v1/codered/steps?lang={lang}")
        assert r_steps.status_code == 200
        steps_body = r_steps.json()
        assert len(steps_body["steps"]) == 5
        assert "not your fault" in steps_body["steps"][0].lower()
        assert steps_body["fallback"] is (lang != "en")

        r_pack = await c.post(
            "/api/v1/codered/takedown-pack",
            json={
                "platforms": ["tiktok", "facebook", "instagram", "telegram", "youtube"],
                "urls": ["https://example.test/post/1"],
                "account_handles": ["@synthetic_abuser"],
                "date_first_seen": "2026-12-01",
                "neutral_summary": "Non-consensual photo threat.",
                "evidence_refs": ["item-seq-1"],
                "lang": lang,
            },
        )
    assert r_pack.status_code == 200
    body = r_pack.json()
    assert len(body["packs"]) == 5
    for p in body["packs"]:
        assert "TODO: verify" in p["report_category"]
        assert p["last_verified"]
        assert p["todo_verify"] is True
        assert p["auto_submitted"] is False
        assert "https://example.test/post/1" in p["text"]
    assert len(store.takedowns) == 5

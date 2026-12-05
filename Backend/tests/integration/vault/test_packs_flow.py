"""S6 integration (Postgres, Redis, MinIO): manifest -> verify by code / upload -> PDF render.

Proves: the manifest is metadata only; `GET /verify/{code}` and `POST /verify` detect a tampered
manifest and a removed item with the exact seq; only the owner can issue or render; rendering
stores nothing but the PDF hash (canary text absent from DB, Redis, object storage, logs, tmp).
The render part needs WeasyPrint (Docker image) and is skipped elsewhere. Synthetic data only.
"""

from __future__ import annotations

import base64
import copy
import hashlib
import io
import os
import secrets
import tempfile
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi import FastAPI
from pydantic import SecretStr

from app.core.logging import configure_logging
from app.core.settings import Settings
from app.db.session import create_engine
from app.main import create_app
from tests.helpers.vault_client import VaultClient, b64u
from tests.integration.auth.conftest import csrf
from tests.privacy.erasure import dump_db_text, dump_redis

pytestmark = pytest.mark.integration
PIN = "246810"
GEEZ = "ሰላም፣ ይህ የሙከራ መልእክት ነው"  # synthetic


def _weasyprint_ok() -> bool:
    try:
        import weasyprint  # noqa: F401
    except (ImportError, OSError):
        return False
    return True


@dataclass
class PackApi:
    app: FastAPI
    settings: Settings
    logs: io.StringIO

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app),
            base_url="http://test",
            headers={"user-agent": f"Mozilla/5.0 synthetic {secrets.token_hex(4)}"},
        )


@pytest.fixture
async def api(db_url: str) -> AsyncIterator[PackApi]:
    settings = Settings(
        app_env="test",
        database_url=db_url,
        secret_key=SecretStr(secrets.token_urlsafe(32)),
        hmac_pepper=SecretStr(secrets.token_urlsafe(32)),
        argon2_profile="min",
        pack_verify_url="https://verify.example.invalid/verify",
    )
    app = create_app(settings)
    logs = io.StringIO()
    configure_logging("DEBUG", stream=logs)
    async with app.router.lifespan_context(app):
        yield PackApi(app, settings, logs)


async def _her_case(c: httpx.AsyncClient, n: int = 3) -> tuple[uuid.UUID, list[str]]:
    r = await c.post(
        "/api/v1/auth/code/register",
        json={"secret": b64u(secrets.token_bytes(32)), "language": "en"},
    )
    uid = uuid.UUID(r.json()["id"])
    _vc, bag = VaultClient.create_with_keybag(user_id=uid, pin=PIN)
    await c.put("/api/v1/me/keybag", json=bag, headers=csrf(c))
    vc = VaultClient.unlock_from_keybag(uid, (await c.get("/api/v1/me/keybag")).json(), PIN)
    r = await c.post("/api/v1/cases", json={"title_ct": b64u(vc.encrypt_title("synthetic"))},
                     headers=csrf(c))  # fmt: skip
    case_id = uuid.UUID(r.json()["id"])
    texts = []
    for i in range(n):
        text = f"{GEEZ} {i}"
        up = vc.seal_item(
            case_id=case_id,
            plaintext=text,
            captured_at=datetime(2026, 11, 20, 9, tzinfo=UTC) + timedelta(hours=i),
        )
        r = await c.post(
            f"/api/v1/cases/{case_id}/items",
            files={"file": ("x.bin", up.ciphertext, "application/octet-stream")},
            data={"metadata": up.metadata_json(expected_seq=i)},
            headers=csrf(c),
        )
        assert r.status_code == 201, r.text
        texts.append(text)
    return case_id, texts  # fmt: skip


async def test_manifest_verify_and_tamper_detection(api: PackApi) -> None:
    async with api.client() as her, api.client() as other, api.client() as anon:
        case_id, texts = await _her_case(her)
        r = await her.post(f"/api/v1/cases/{case_id}/manifest", headers=csrf(her))
        assert r.status_code == 201, r.text
        issued = r.json()
        manifest, sig, code = issued["manifest"], issued["signature"], issued["code"]
        assert manifest["item_count"] == 3
        assert not any(t in str(manifest) for t in texts)  # metadata only

        # Public verification by code (no account needed), typo-tolerant formatting.
        r = await anon.get(f"/api/v1/verify/{code.lower().replace('-', '')}")
        assert r.status_code == 200, r.text
        v = r.json()
        assert v["valid"] is True
        assert v["found"] is True
        assert v["item_count"] == 3
        assert str(case_id) not in r.text
        bad = code[:-1] + ("0" if code[-1] != "0" else "1")
        assert (await anon.get(f"/api/v1/verify/{bad}")).status_code == 422
        assert (await anon.get("/api/v1/verify/AAAA-AAAA-AAAA-AAAA-0")).status_code in (404, 422)

        # Upload: intact, edited, removed item.
        r = await anon.post("/api/v1/verify", json={"manifest": manifest, "signature": sig})
        assert r.json()["valid"] is True
        assert r.json()["found"] is True
        edited = copy.deepcopy(manifest)
        edited["items"][1]["item_hash"] = "0" * 64
        r = await anon.post("/api/v1/verify", json={"manifest": edited, "signature": sig})
        body = r.json()
        assert body["valid"] is False
        assert body["signature_valid"] is False
        assert body["broken_seq"] == 2
        removed = copy.deepcopy(manifest)
        del removed["items"][1]
        r = await anon.post("/api/v1/verify", json={"manifest": removed, "signature": sig})
        body = r.json()
        assert body["valid"] is False
        assert body["chain_valid"] is False
        assert body["broken_seq"] == 2

        # Only the owner can issue or render.
        await other.post(
            "/api/v1/auth/code/register",
            json={"secret": b64u(secrets.token_bytes(32)), "language": "en"},
        )
        assert (
            await other.post(f"/api/v1/cases/{case_id}/manifest", headers=csrf(other))
        ).status_code == 404
        r = await other.post("/api/v1/packs/render", json={"code": code}, headers=csrf(other))
        assert r.status_code == 404
        assert (await anon.post("/api/v1/packs/render", json={"code": code})).status_code == 401
        r = await her.post(
            "/api/v1/packs/render",
            json={"code": code, "items": [{"seq": 9, "text": "x"}]},
            headers=csrf(her),
        )
        assert r.status_code == 422
        r = await her.post(
            "/api/v1/packs/render", json={"code": code, "manifest": edited}, headers=csrf(her)
        )
        assert r.status_code == 409  # fmt: skip


@pytest.mark.skipif(not _weasyprint_ok(), reason="WeasyPrint/Pango only in the Docker image")
async def test_render_stores_nothing_but_the_pdf_hash(api: PackApi) -> None:
    from pypdf import PdfReader

    canary = f"ZGCANARY-{secrets.token_hex(6)}"
    async with api.client() as her:
        case_id, texts = await _her_case(her, n=2)
        issued = (await her.post(f"/api/v1/cases/{case_id}/manifest", headers=csrf(her))).json()
        before_tmp = set(os.listdir(tempfile.gettempdir()))
        tiny_png = base64.b64encode(
            b"\x89PNG\r\n\x1a\n" + b"\x00" * 8
        ).decode()  # invalid image -> rejected
        r = await her.post("/api/v1/packs/render", headers=csrf(her), json={
            "code": issued["code"], "manifest": issued["manifest"], "lang": "am",
            "items": [{"seq": 1, "image_b64": tiny_png, "image_type": "image/png"}],
        })  # fmt: skip
        assert r.status_code == 422
        r = await her.post("/api/v1/packs/render", headers=csrf(her), json={
            "code": issued["code"], "lang": "am",
            "items": [{"seq": 1, "text": f"{texts[0]} {canary}"}, {"seq": 2, "text": texts[1]}],
        })  # fmt: skip
        assert r.status_code == 200, r.text
        assert r.headers["content-type"] == "application/pdf"
        assert r.headers["cache-control"] == "no-store"
        assert canary not in r.headers.get("content-disposition", "")
        pdf = r.content
        text = "".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(pdf)).pages).replace(
            "\x00", ""
        )
        assert canary in text
        assert "".join(GEEZ.split()) in "".join(text.split())
        assert set(os.listdir(tempfile.gettempdir())) == before_tmp

        digest = hashlib.sha256(pdf).hexdigest()
        assert r.headers["x-pack-sha256"] == digest
        v = (await her.get(f"/api/v1/verify/{issued['code']}")).json()
        assert v["pdf_sha256"] == digest

        engine = create_engine(api.settings.database_url, role=None)
        try:
            db_text = await dump_db_text(engine)
        finally:
            await engine.dispose()
        resources = api.app.state.resources
        redis_text = await dump_redis(resources.redis)
        s3 = resources.s3
        keys = [o["Key"] for o in s3.list_objects_v2(Bucket=api.settings.s3_bucket)
                .get("Contents", [])]  # fmt: skip
        blobs = b"".join(s3.get_object(Bucket=api.settings.s3_bucket, Key=k)["Body"].read()
                         for k in keys)  # fmt: skip
        for sink, hay in (("db", db_text), ("redis", redis_text), ("logs", api.logs.getvalue()),
                          ("s3", blobs.decode("latin-1"))):  # fmt: skip
            assert canary not in hay, sink
        assert digest in db_text  # only the PDF hash is kept

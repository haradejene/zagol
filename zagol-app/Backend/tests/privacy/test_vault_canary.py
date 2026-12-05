"""Privacy canary test for vault core: zero plaintext in logs, DB, or object storage."""

from __future__ import annotations

import io
import uuid
from datetime import UTC, datetime

import httpx
import pytest

from app.core.logging import configure_logging
from app.core.settings import Settings
from app.main import create_app
from tests.helpers.vault_client import VaultClient, b64u
from tests.helpers.vault_fakes import install_vault_fakes
from tests.privacy.canary import Canaries, scan

pytestmark = pytest.mark.privacy


async def test_vault_stores_no_plaintext_anywhere() -> None:
    canaries = Canaries()
    uid = uuid.uuid4()
    cfg = Settings(app_env="test", readiness_timeout_s=0.2)
    app = create_app(cfg)
    store, s3, _ = install_vault_fakes(app, bucket=cfg.s3_bucket, user_id=uid)

    log_buf = io.StringIO()
    configure_logging("DEBUG", stream=log_buf)

    vc = VaultClient(user_id=uid)
    secret_title = f"{canaries.message} {canaries.geez}"
    secret_body = " ".join(canaries.all().values())
    secret_sender = f"{canaries.phone} {canaries.email} {canaries.handle}"

    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        r_case = await c.post(
            "/api/v1/cases",
            json={"title_ct": b64u(vc.encrypt_title(secret_title))},
            headers={"user-agent": canaries.email},
        )
        assert r_case.status_code == 201
        case_id = uuid.UUID(r_case.json()["id"])

        up = vc.seal_item(
            case_id=case_id,
            plaintext=secret_body,
            captured_at=datetime(2026, 12, 4, 14, 0, 0, tzinfo=UTC),
            sender=secret_sender,
            category="sextortion",
            severity="critical",
        )
        r_item = await c.post(
            f"/api/v1/cases/{case_id}/items",
            files={"file": (f"{canaries.message}.bin", up.ciphertext, "application/octet-stream")},
            data={"metadata": up.metadata_json()},
        )
        assert r_item.status_code == 201

        r_chain = await c.get(f"/api/v1/cases/{case_id}/chain")
        assert r_chain.status_code == 200
        r_blob = await c.get(f"/api/v1/items/{up.item_id}/blob")
        assert r_blob.status_code == 200

        # Bad metadata carrying canary content must not leak into error response or logs
        r_bad = await c.post(
            f"/api/v1/cases/{case_id}/items",
            files={"file": (f"{canaries.message}.bin", b"cipher", "application/octet-stream")},
            data={"metadata": f'{{"bad": "{canaries.message}"}}'},
        )
        assert r_bad.status_code == 422

    blob_text = "\n".join(f"{k}: {v!r}" for k, v in s3.all_bytes())
    sinks = {
        "logs": log_buf.getvalue(),
        "db": store.dump_text(),
        "s3_blobs": blob_text,
        "http_error": f"{r_bad.status_code} {dict(r_bad.headers)} {r_bad.text}",
        "http_meta": f"{r_case.text}\n{r_item.text}\n{r_chain.text}",
    }
    hits = scan(sinks, canaries)
    assert hits == [], hits

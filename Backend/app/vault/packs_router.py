"""Evidence packs and verification API (SRS FR-EVD-7/8, ARCHITECTURE 5-6).

- `POST /cases/{id}/manifest` (owner): signs a metadata-only manifest, stores it with its
  verification code (`packs`), returns both.
- `POST /packs/render` (owner): renders the court-ready PDF in memory from plaintext her device
  decrypted; only the PDF hash is kept. Nothing else is stored, cached or logged.
- `GET /verify/{code}` and `POST /verify` (public, rate limited): integrity report from hashes and
  signatures only; no content and no account data in the response.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import time
import uuid
from typing import Annotated, Any, Literal

import anyio
from fastapi import APIRouter, Depends, Request, Response
from nacl.signing import SigningKey
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.ai.ocr import validate_and_strip_image
from app.ai.router import TemplatesDep
from app.auth.deps import DB, SettingsDep
from app.auth.rbac import CurrentUser
from app.core.audit import record as audit
from app.core.errors import ProblemError
from app.core.i18n import negotiate
from app.core.logging import get_logger
from app.core.ratelimit import rate_limit
from app.core.time import utcnow
from app.db.models import Pack
from app.vault import service
from app.vault.crypto import key_id_for
from app.vault.packs import build_manifest, canonical_json, normalise_code, sign_manifest
from app.vault.render import RenderItem, build_html, render_pdf
from app.vault.verify import VerifyReport, verify_manifest

log = get_logger(__name__)
router = APIRouter(tags=["packs"])
MAX_TEXT = 20_000
MAX_IMAGE_BYTES = 5_242_880


def _signing_key(request: Request) -> SigningKey:
    key: SigningKey = request.app.state.signing_key
    return key


SigningKeyDep = Annotated[SigningKey, Depends(_signing_key)]


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _unb64(data: str, field: str) -> bytes:
    try:
        return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))
    except (binascii.Error, ValueError):
        raise ProblemError(422, "invalid_base64", extra={"field": field}) from None


class ManifestOut(BaseModel):
    code: str = Field(description="Verification code printed on the pack (with check character).")
    manifest: dict[str, Any] = Field(description="Signed manifest: hashes and metadata only.")
    signature: str = Field(description="Ed25519 signature (base64url) over the manifest.")
    key_id: str
    verify_path: str


class RenderItemIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    seq: int = Field(ge=1)
    text: str | None = Field(default=None, max_length=MAX_TEXT)
    image_b64: str | None = Field(default=None, max_length=7_000_000)
    image_type: Literal["image/png", "image/jpeg", "image/webp"] | None = None


class RenderIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(max_length=32)
    manifest: dict[str, Any] | None = Field(
        default=None, description="Optional: must equal the stored manifest if sent."
    )
    lang: Literal["en", "am", "om", "ti"] = "en"
    items: list[RenderItemIn] = Field(default_factory=list, max_length=200)


class VerifyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    manifest: dict[str, Any]
    signature: str = Field(max_length=200)


class VerifyOut(BaseModel):
    valid: bool
    found: bool = Field(description="A pack with this code was issued by this server.")
    signature_valid: bool
    chain_valid: bool
    receipts_valid: bool
    broken_seq: int | None
    reason: str | None
    signer_key_id: str
    issued_at: str | None
    item_count: int
    code: str | None
    pdf_sha256: str | None = None


def _out(r: VerifyReport, *, found: bool, pdf_sha256: str | None = None) -> VerifyOut:
    return VerifyOut(
        valid=r.valid, found=found, signature_valid=r.signature_valid, chain_valid=r.chain_valid,
        receipts_valid=r.receipts_valid, broken_seq=r.broken_seq, reason=r.reason,
        signer_key_id=r.signer_key_id, issued_at=r.issued_at, item_count=r.item_count,
        code=r.code, pdf_sha256=pdf_sha256,
    )  # fmt: skip


@router.post(
    "/cases/{case_id}/manifest",
    response_model=ManifestOut,
    status_code=201,
    dependencies=[Depends(rate_limit("pack_manifest", limit=30, window_s=3600))],
    summary="Issue a signed pack manifest and verification code (metadata only)",
)
async def issue_manifest(
    case_id: uuid.UUID, principal: CurrentUser, db: DB, signing_key: SigningKeyDep
) -> ManifestOut:
    data = await service.get_case_chain(db, signing_key, user_id=principal.user_id, case_id=case_id)
    if not data.verify_result.valid:
        raise ProblemError(
            409, "chain_invalid", extra={"broken_seq": data.verify_result.broken_seq}
        )
    manifest = build_manifest(
        case_id=case_id,
        genesis_hash=data.case.genesis_hash,
        items=data.items,
        receipts=data.receipts,
        key_id=data.key_id,
    )
    sig, code = sign_manifest(signing_key, manifest)
    db.add(Pack(code=code, case_id=case_id, user_id=principal.user_id, manifest_json=manifest,
                manifest_sig=sig, key_id=data.key_id))  # fmt: skip
    await audit(db, actor_kind="user", actor_id=principal.user_id, action="vault.pack.issued",
                target_kind="case", target_id=case_id, meta={"items": len(data.items)})  # fmt: skip
    return ManifestOut(
        code=code, manifest=manifest, signature=_b64(sig), key_id=data.key_id,
        verify_path=f"/api/v1/verify/{code}",
    )  # fmt: skip


def _render_items(body: RenderIn, seqs: set[int]) -> list[RenderItem]:
    out: list[RenderItem] = []
    seen: set[int] = set()
    for it in body.items:
        if it.seq not in seqs or it.seq in seen:
            raise ProblemError(422, "unknown_item_seq", extra={"seq": it.seq})
        seen.add(it.seq)
        png: bytes | None = None
        if it.image_b64 is not None:
            raw = _unb64(it.image_b64, "image_b64")
            png = validate_and_strip_image(
                raw, content_type=it.image_type, max_bytes=MAX_IMAGE_BYTES
            ).png_bytes
        out.append(RenderItem(seq=it.seq, text=it.text, image_png=png))
    return out


@router.post(
    "/packs/render",
    dependencies=[Depends(rate_limit("pack_render", limit=10, window_s=600))],
    summary="Render the court-ready PDF in memory (nothing is stored except the PDF hash)",
    responses={200: {"content": {"application/pdf": {}}}},
)
async def render_pack(
    body: RenderIn,
    principal: CurrentUser,
    db: DB,
    settings: SettingsDep,
    templates: TemplatesDep,
    signing_key: SigningKeyDep,
) -> Response:
    code = normalise_code(body.code)
    if code is None:
        raise ProblemError(422, "invalid_code")
    pack = await db.scalar(select(Pack).where(Pack.code == code, Pack.user_id == principal.user_id))
    if pack is None:
        raise ProblemError(404, "pack_not_found")
    if body.manifest is not None and canonical_json(body.manifest) != canonical_json(
        pack.manifest_json
    ):
        raise ProblemError(409, "manifest_mismatch")
    manifest = pack.manifest_json
    report = verify_manifest(manifest, pack.manifest_sig, bytes(signing_key.verify_key))
    items = _render_items(body, {int(e["seq"]) for e in manifest.get("items", [])})
    verify_url = (
        f"{settings.pack_verify_url.rstrip('/')}/{code}" if settings.pack_verify_url else ""
    )
    started = time.perf_counter()
    doc = build_html(manifest, report, code, items, templates=templates,
                     lang=negotiate(body.lang), verify_url=verify_url)  # fmt: skip
    pdf = await anyio.to_thread.run_sync(render_pdf, doc)
    digest = hashlib.sha256(pdf).hexdigest()
    pack.pdf_sha256, pack.rendered_at = digest, utcnow()
    await audit(db, actor_kind="user", actor_id=principal.user_id, action="vault.pack.rendered",
                target_kind="case", target_id=pack.case_id,
                meta={"items": len(items), "bytes": len(pdf)})  # fmt: skip
    log.info("pack_rendered", bytes=len(pdf), items=len(items),
             ms=round((time.perf_counter() - started) * 1000, 1))  # fmt: skip
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={
            "Cache-Control": "no-store",
            "Content-Disposition": f'attachment; filename="evidence-pack-{code}.pdf"',
            "X-Pack-SHA256": digest,
        },
    )


_VERIFY_DEPS = [Depends(rate_limit("pack_verify", limit=60, window_s=600))]


@router.get(
    "/verify/{code}",
    response_model=VerifyOut,
    dependencies=_VERIFY_DEPS,
    summary="Verify a pack by its code (public; hashes and signatures only)",
)
async def verify_by_code(code: str, db: DB, signing_key: SigningKeyDep) -> VerifyOut:
    canonical = normalise_code(code)
    if canonical is None:
        raise ProblemError(422, "invalid_code", detail="Check the code for typing mistakes.")
    pack = await db.scalar(select(Pack).where(Pack.code == canonical))
    if pack is None:
        raise ProblemError(404, "pack_not_found")
    report = verify_manifest(pack.manifest_json, pack.manifest_sig, bytes(signing_key.verify_key))
    return _out(report, found=True, pdf_sha256=pack.pdf_sha256)


@router.post(
    "/verify",
    response_model=VerifyOut,
    dependencies=_VERIFY_DEPS,
    summary="Verify an uploaded manifest + signature (detects edits and removed items)",
)
async def verify_upload(body: VerifyIn, db: DB, signing_key: SigningKeyDep) -> VerifyOut:
    sig = _unb64(body.signature, "signature")
    vk = bytes(signing_key.verify_key)
    report = verify_manifest(body.manifest, sig, vk)
    pack = await db.scalar(select(Pack).where(Pack.code == report.code)) if report.code else None
    found = pack is not None and pack.key_id == key_id_for(vk)
    return _out(report, found=found, pdf_sha256=pack.pdf_sha256 if pack else None)

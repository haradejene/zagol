"""Vault routes (`/api/v1/cases/*`, `/api/v1/items/*`) — FR-EVD & ARCHITECTURE §6.

Every route requires Tier 1+ authentication (`CurrentUser`) and ownership of the case/item.
The server never receives plaintext or private keys on these routes.
"""

from __future__ import annotations

import base64
import binascii
import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile
from nacl.signing import SigningKey
from pydantic import ValidationError

from app.auth.deps import DB, SettingsDep, get_resources
from app.auth.rbac import CurrentUser
from app.core.errors import ProblemError
from app.core.resources import Resources
from app.core.time import ensure_utc
from app.db.models.vault import Case, ChainReceipt, EvidenceItem
from app.vault import service
from app.vault.schemas import (
    CaseChainOut,
    CaseCreateIn,
    CaseNotesIn,
    CaseNotesOut,
    CaseOut,
    CasePatchIn,
    ChainLinkOut,
    ItemCategory,
    ItemCreateOut,
    ItemMetadataIn,
    ItemOut,
    ItemSeverity,
    ItemSource,
    ReceiptOut,
)

router = APIRouter(tags=["vault"])


def _signing_key(request: Request) -> SigningKey:
    key: SigningKey = request.app.state.signing_key
    return key


SigningKeyDep = Annotated[SigningKey, Depends(_signing_key)]
ResourcesDep = Annotated[Resources, Depends(get_resources)]


def _case_out(case: Case, item_count: int) -> CaseOut:
    return CaseOut(
        id=case.id,
        title_ct=case.title_ct,
        status=case.status,
        share_mode=case.share_mode,
        insight_opt_in=case.insight_opt_in,
        genesis_hash=case.genesis_hash,
        last_chain_hash=case.last_chain_hash,
        next_seq=case.next_seq,
        item_count=item_count,
        created_at=case.created_at,
        updated_at=case.updated_at,
    )


def _item_out(item: EvidenceItem) -> ItemOut:
    return ItemOut(
        id=item.id,
        case_id=item.case_id,
        seq=item.seq,
        source=item.source,
        wrapped_item_key=item.wrapped_item_key,
        sender_ct=item.sender_ct,
        sender_tag=item.sender_tag,
        captured_at=item.captured_at,
        category=item.category,
        severity=item.severity,
        reason_codes=list(item.reason_codes),
        item_hash=item.item_hash,
        prev_chain_hash=item.prev_chain_hash,
        chain_hash=item.chain_hash,
        size_bytes=item.size_bytes,
        mime=item.mime,
        created_at=item.created_at,
    )


def _receipt_out(r: ChainReceipt) -> ReceiptOut:
    return ReceiptOut(
        id=r.id,
        case_id=r.case_id,
        seq=r.seq,
        chain_hash=r.chain_hash,
        received_at=r.received_at,
        signature=r.signature,
        key_id=r.key_id,
    )


@router.get("/cases", response_model=list[CaseOut], summary="List her encrypted cases")
async def list_cases(
    principal: CurrentUser,
    db: DB,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[CaseOut]:
    rows = await service.list_cases(db, user_id=principal.user_id, limit=limit)
    return [_case_out(c, count) for c, count in rows]


@router.post("/cases", response_model=CaseOut, status_code=201, summary="Create an encrypted case")
async def create_case(
    body: CaseCreateIn,
    principal: CurrentUser,
    db: DB,
) -> CaseOut:
    case, count = await service.create_case(
        db,
        user_id=principal.user_id,
        title_ct=body.title_ct,
        insight_opt_in=body.insight_opt_in,
    )
    return _case_out(case, count)


@router.get("/cases/{case_id}", response_model=CaseOut, summary="Get case metadata")
async def get_case(case_id: uuid.UUID, principal: CurrentUser, db: DB) -> CaseOut:
    case, count = await service.get_case(db, user_id=principal.user_id, case_id=case_id)
    return _case_out(case, count)


@router.patch("/cases/{case_id}", response_model=CaseOut, summary="Update case metadata")
async def patch_case(
    case_id: uuid.UUID,
    body: CasePatchIn,
    principal: CurrentUser,
    db: DB,
) -> CaseOut:
    case, count = await service.patch_case(
        db,
        user_id=principal.user_id,
        case_id=case_id,
        title_ct=body.title_ct,
        status=body.status,
        insight_opt_in=body.insight_opt_in,
    )
    return _case_out(case, count)


@router.get(
    "/cases/{case_id}/notes",
    response_model=CaseNotesOut,
    summary="Her private case notes (ciphertext only)",
)
async def get_case_notes(case_id: uuid.UUID, principal: CurrentUser, db: DB) -> CaseNotesOut:
    notes_ct, updated_at = await service.get_case_notes(
        db, user_id=principal.user_id, case_id=case_id
    )
    return CaseNotesOut(notes_ct=notes_ct, updated_at=updated_at)


@router.put(
    "/cases/{case_id}/notes",
    response_model=CaseNotesOut,
    summary="Replace or clear her private case notes (ciphertext only)",
    description=(
        "Notes are encrypted in her browser and stored apart from the evidence: they never "
        "change items, the hash chain or packs (FR-EVD-9). `notes_ct: null` clears them."
    ),
)
async def put_case_notes(
    case_id: uuid.UUID, body: CaseNotesIn, principal: CurrentUser, db: DB
) -> CaseNotesOut:
    notes_ct, updated_at = await service.put_case_notes(
        db, user_id=principal.user_id, case_id=case_id, notes_ct=body.notes_ct
    )
    return CaseNotesOut(notes_ct=notes_ct, updated_at=updated_at)


@router.delete(
    "/cases/{case_id}",
    status_code=204,
    summary="Delete a case, its items, receipts, and ciphertext blobs",
)
async def delete_case(
    case_id: uuid.UUID,
    principal: CurrentUser,
    db: DB,
    settings: SettingsDep,
    resources: ResourcesDep,
) -> None:
    await service.delete_case(
        db,
        resources.s3,
        settings.s3_bucket,
        user_id=principal.user_id,
        case_id=case_id,
    )


@router.post(
    "/cases/{case_id}/items",
    response_model=ItemCreateOut,
    status_code=201,
    summary="Upload encrypted evidence blob + metadata; server assigns seq and signs receipt",
)
async def create_item(
    case_id: uuid.UUID,
    principal: CurrentUser,
    db: DB,
    settings: SettingsDep,
    resources: ResourcesDep,
    signing_key: SigningKeyDep,
    file: Annotated[UploadFile, File(description="AEAD ciphertext blob (no plaintext).")],
    metadata: Annotated[str, Form(description="JSON-encoded ItemMetadataIn.")],
) -> ItemCreateOut:
    try:
        meta = ItemMetadataIn.model_validate_json(metadata)
    except ValidationError as exc:
        errors = [
            {"loc": list(e["loc"]), "type": e["type"]}
            for e in exc.errors(include_url=False, include_context=False)
        ]
        raise ProblemError(
            422,
            "validation_error",
            detail="One or more fields failed validation.",
            extra={"errors": errors},
        ) from None

    ciphertext = await file.read()
    item, receipt = await service.append_item(
        db,
        resources.s3,
        settings.s3_bucket,
        signing_key,
        user_id=principal.user_id,
        case_id=case_id,
        meta=meta,
        ciphertext=ciphertext,
        max_bytes=settings.vault_item_max_bytes,
    )
    return ItemCreateOut(item=_item_out(item), receipt=_receipt_out(receipt))


@router.get("/cases/{case_id}/items", response_model=list[ItemOut], summary="List case items")
async def list_items(
    case_id: uuid.UUID,
    principal: CurrentUser,
    db: DB,
    severity: ItemSeverity | None = None,
    category: ItemCategory | None = None,
    source: ItemSource | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    sender_tag: str | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[ItemOut]:
    try:
        since_utc = ensure_utc(since) if since is not None else None
        until_utc = ensure_utc(until) if until is not None else None
    except ValueError:
        raise ProblemError(422, "validation_error") from None
    tag_bytes: bytes | None = None
    if sender_tag is not None:
        try:
            tag_bytes = base64.urlsafe_b64decode(sender_tag + "=" * (-len(sender_tag) % 4))
        except (binascii.Error, ValueError):
            raise ProblemError(422, "validation_error") from None
        if len(tag_bytes) != 32:
            raise ProblemError(422, "validation_error")
    items = await service.list_items(
        db,
        user_id=principal.user_id,
        case_id=case_id,
        severity=severity,
        category=category,
        source=source,
        since=since_utc,
        until=until_utc,
        sender_tag=tag_bytes,
        limit=limit,
    )
    return [_item_out(it) for it in items]


@router.get(
    "/cases/{case_id}/chain",
    response_model=CaseChainOut,
    summary="Return ordered hash chain, Ed25519 receipts, and verification state",
)
async def get_case_chain(
    case_id: uuid.UUID,
    principal: CurrentUser,
    db: DB,
    signing_key: SigningKeyDep,
) -> CaseChainOut:
    data = await service.get_case_chain(
        db,
        signing_key,
        user_id=principal.user_id,
        case_id=case_id,
    )
    return CaseChainOut(
        case_id=data.case.id,
        genesis_hash=data.case.genesis_hash,
        server_verify_key=data.server_verify_key,
        key_id=data.key_id,
        chain_valid=data.verify_result.valid,
        broken_seq=data.verify_result.broken_seq,
        items=[
            ChainLinkOut(
                seq=it.seq,
                item_id=it.id,
                item_hash=it.item_hash,
                prev_chain_hash=it.prev_chain_hash,
                chain_hash=it.chain_hash,
                captured_at=it.captured_at,
            )
            for it in data.items
        ],
        receipts=[_receipt_out(r) for r in data.receipts],
    )


@router.get(
    "/items/{item_id}/blob",
    summary="Download raw ciphertext blob only (no plaintext)",
    responses={200: {"content": {"application/octet-stream": {}}}},
)
async def get_item_blob(
    item_id: uuid.UUID,
    principal: CurrentUser,
    db: DB,
    settings: SettingsDep,
    resources: ResourcesDep,
) -> Response:
    ciphertext = await service.get_item_blob(
        db,
        resources.s3,
        settings.s3_bucket,
        user_id=principal.user_id,
        item_id=item_id,
    )
    return Response(
        content=ciphertext,
        media_type="application/octet-stream",
        headers={"Cache-Control": "no-store"},
    )


@router.delete("/items/{item_id}", status_code=204, summary="Delete an evidence item and its blob")
async def delete_item(
    item_id: uuid.UUID,
    principal: CurrentUser,
    db: DB,
    settings: SettingsDep,
    resources: ResourcesDep,
) -> None:
    await service.delete_item(
        db,
        resources.s3,
        settings.s3_bucket,
        user_id=principal.user_id,
        item_id=item_id,
    )

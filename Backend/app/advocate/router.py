"""Her side of advocate sharing (SRS FR-SUB-1..6, ARCHITECTURE 5-6). Tier 1 (FR-REG-4).

`GET /share/orgs` -> `GET /share/preview` -> `POST /share` (draft) -> `PUT /share/{id}/items/{item}`
(ciphertext) -> `POST /share/{id}/submit`. Then `GET /share`, `GET /share/{id}`, thread, withdraw.
Nothing is sent to anyone until she submits; nothing is ever sent to police or platforms.
"""

from __future__ import annotations

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import select

from app.advocate import orgs, sharing, threads
from app.advocate.audit import audit
from app.advocate.catalogue import referral_directory
from app.advocate.codec import dec, enc
from app.advocate.schemas import (
    DraftItemOut,
    DraftOut,
    MessageIn,
    MessageOut,
    OrgSummary,
    PlanOut,
    Posted,
    PreviewOut,
    RecipientOut,
    ReferralSeen,
    ShareIn,
    ShareOut,
    ThreadOut,
)
from app.advocate.subscriptions import PLAN_FEATURES, get_subscription, state_of
from app.ai.router import TemplatesDep
from app.auth.deps import DB, SettingsDep, get_resources
from app.auth.rbac import CurrentUser
from app.auth.tokens import pepper_bytes
from app.core.errors import ProblemError
from app.core.i18n import negotiate
from app.core.ratelimit import rate_limit
from app.core.resources import Resources
from app.db.models import Organization, OrgMember, SharedCase

router = APIRouter(prefix="/share", tags=["share"])
plans_router = APIRouter(tags=["plans"])
ResourcesDep = Annotated[Resources, Depends(get_resources)]
KEY_MAX = 256
_OCTET_BODY = {
    "required": True,
    "content": {"application/octet-stream": {"schema": {"type": "string", "format": "binary"}}},
}


def _recipients(members: list[OrgMember] | tuple[OrgMember, ...]) -> list[RecipientOut]:
    return [RecipientOut(member_id=m.id, public_key=enc(m.public_key or b"")) for m in members]


async def _share_out(db: DB, shared: SharedCase, org: Organization, *, detail: bool) -> ShareOut:
    directory = referral_directory()
    refs = await sharing.referrals_of(db, shared.id) if detail else []
    return ShareOut(
        id=shared.id,
        case_id=shared.case_id,
        org=OrgSummary(id=org.id, name=org.name),
        mode=shared.share_mode,
        case_code=shared.case_code,
        status=shared.status,
        allow_referral=shared.allow_referral,
        shared_at=shared.shared_at,
        status_changed_at=shared.status_changed_at,
        withdrawn_at=shared.withdrawn_at,
        referrals=[
            ReferralSeen(
                referral_id=r.referral_id,
                name=directory[r.referral_id].name if r.referral_id in directory else r.referral_id,
                kind=directory[r.referral_id].kind if r.referral_id in directory else "unknown",
                referred_at=r.referred_at,
            )
            for r in refs
        ],
        thread_public_key=enc(shared.thread_public_key) if detail else None,
        thread_key_wrapped=enc(shared.thread_key_wrapped) if detail else None,
    )


@router.get("/orgs", response_model=list[OrgSummary], summary="Organisations that can receive")
async def receiving_orgs(principal: CurrentUser, db: DB) -> list[OrgSummary]:
    rows = await db.execute(
        select(Organization.id, Organization.name)
        .where(
            Organization.status == "active",
            Organization.id.in_(select(OrgMember.org_id).where(OrgMember.public_key.is_not(None))),
        )
        .order_by(Organization.name)
    )
    return [OrgSummary(id=r.id, name=r.name) for r in rows]


@router.get(
    "/preview",
    response_model=PreviewOut,
    summary="Preview exactly what the organisation will see, and the recipient keys",
)
async def preview(
    principal: CurrentUser,
    db: DB,
    templates: TemplatesDep,
    org_id: uuid.UUID,
    mode: Literal["anonymous", "identified"],
    items: Annotated[int, Query(ge=1, le=50)] = 1,
    allow_referral: bool = False,
    lang: str | None = None,
) -> PreviewOut:
    org, members = await sharing.preview(db, org_id)
    ai = "ai" in state_of(await get_subscription(db, org_id)).features
    lg = negotiate(lang or principal.language)

    def t(key: str, **kw: object) -> str:
        return templates.get("advocate", key, lg, **kw).text

    lines = [
        t("preview_intro", org=org.name),
        t("preview_items", count=items),
        t("preview_anonymous", code_hint="ZG-XXXX-XXXX")
        if mode == "anonymous"
        else t("preview_identified"),
    ]
    if ai:
        lines.append(t("preview_ai" if mode == "anonymous" else "preview_ai_identified"))
    lines += [
        t("preview_referral_on" if allow_referral else "preview_referral_off"),
        t("preview_withdraw"),
        t("preview_no_report"),
    ]
    return PreviewOut(
        org=OrgSummary(id=org.id, name=org.name),
        mode=mode,
        recipients=_recipients(list(members)),
        lines=lines,
        ai_enabled=ai,
    )


@router.post(
    "",
    response_model=DraftOut,
    status_code=201,
    dependencies=[Depends(rate_limit("share_create", limit=20, window_s=3600))],
    summary="Create a share draft: item keys wrapped to every recipient; upload blobs next",
)
async def create_share(
    body: ShareIn, principal: CurrentUser, db: DB, settings: SettingsDep
) -> DraftOut:
    drafts = [
        sharing.ItemDraft(
            ref=i.ref,
            kind=i.kind,
            size_bytes=i.size_bytes,
            mime=i.mime,
            wrapped_keys={m: dec(k, "wrapped_keys", max_len=KEY_MAX) for m, k in
                          i.wrapped_keys.items()},
            captured_at=i.captured_at,
            category=i.category,
            severity=i.severity,
            reason_codes=tuple(i.reason_codes),
            item_hash=i.item_hash,
        )
        for i in body.items
    ]  # fmt: skip
    if len({i.ref for i in body.items}) != len(body.items):
        raise ProblemError(422, "duplicate_ref")
    if any(i.size_bytes > settings.vault_item_max_bytes for i in body.items):
        raise ProblemError(413, "payload_too_large")
    draft = await sharing.create_draft(
        db,
        user_id=principal.user_id,
        org_id=body.org_id,
        case_id=body.case_id,
        mode=body.mode,
        allow_referral=body.allow_referral,
        thread_public_key=dec(body.thread_public_key, "thread_public_key", max_len=32, exact=32),
        thread_key_wrapped=dec(body.thread_key_wrapped, "thread_key_wrapped", max_len=KEY_MAX),
        items=drafts,
        pepper=pepper_bytes(settings),
    )
    sid = draft.shared.id
    return DraftOut(
        id=sid,
        case_code=draft.shared.case_code,
        status="draft",
        items=[
            DraftItemOut(ref=ref, id=iid, upload_path=f"/api/v1/share/{sid}/items/{iid}")
            for ref, iid in sorted(draft.item_ids.items())
        ],
    )


@router.put(
    "/{share_id}/items/{item_id}",
    status_code=204,
    summary="Upload one re-encrypted item (raw ciphertext body, application/octet-stream)",
    openapi_extra={"requestBody": _OCTET_BODY},
)
async def upload_item(
    share_id: uuid.UUID,
    item_id: uuid.UUID,
    request: Request,
    principal: CurrentUser,
    db: DB,
    settings: SettingsDep,
    resources: ResourcesDep,
) -> Response:
    data = await request.body()
    if not data:
        raise ProblemError(422, "empty_body")
    await sharing.upload_blob(
        db, resources.s3, settings.s3_bucket,
        user_id=principal.user_id, shared_case_id=share_id, item_id=item_id, data=data,
    )  # fmt: skip
    return Response(status_code=204)


@router.post("/{share_id}/submit", response_model=ShareOut, summary="Send the case (explicit)")
async def submit_share(share_id: uuid.UUID, principal: CurrentUser, db: DB) -> ShareOut:
    shared = await sharing.submit(db, user_id=principal.user_id, shared_case_id=share_id)
    org = await db.get(Organization, shared.org_id)
    items = len(await sharing.items_of(db, shared.id))
    await audit(
        db, actor_kind="user", actor_id=None, action="share.submitted", org_id=shared.org_id,
        target_kind="shared_case", target_id=shared.id, mode=shared.share_mode, items=items,
    )  # fmt: skip
    if org is None:  # pragma: no cover - FK guarantees it
        raise ProblemError(404, "org_not_found")
    return await _share_out(db, shared, org, detail=True)


@router.get("", response_model=list[ShareOut], summary="Her shared cases and their status")
async def list_shares(principal: CurrentUser, db: DB) -> list[ShareOut]:
    return [
        await _share_out(db, s, o, detail=False)
        for s, o in await sharing.list_shares(db, principal.user_id)
    ]


@router.get("/{share_id}", response_model=ShareOut, summary="One shared case, with referrals")
async def get_share(share_id: uuid.UUID, principal: CurrentUser, db: DB) -> ShareOut:
    shared = await sharing.own_share(db, principal.user_id, share_id)
    org = await db.get(Organization, shared.org_id)
    if org is None:  # pragma: no cover
        raise ProblemError(404, "org_not_found")
    return await _share_out(db, shared, org, detail=True)


@router.post(
    "/{share_id}/withdraw",
    response_model=ShareOut,
    summary="Withdraw: deletes everything the organisation could read",
)
async def withdraw_share(
    share_id: uuid.UUID,
    principal: CurrentUser,
    db: DB,
    settings: SettingsDep,
    resources: ResourcesDep,
) -> ShareOut:
    shared, removed = await sharing.withdraw(
        db, resources.s3, settings.s3_bucket, user_id=principal.user_id, shared_case_id=share_id
    )
    await audit(
        db, actor_kind="user", actor_id=None, action="share.withdrawn", org_id=shared.org_id,
        target_kind="shared_case", target_id=shared.id, count=removed,
    )  # fmt: skip
    org = await db.get(Organization, shared.org_id)
    if org is None:  # pragma: no cover
        raise ProblemError(404, "org_not_found")
    return await _share_out(db, shared, org, detail=False)


@router.get("/{share_id}/thread", response_model=ThreadOut, summary="Case thread (ciphertext)")
async def her_thread(share_id: uuid.UUID, principal: CurrentUser, db: DB) -> ThreadOut:
    shared = await sharing.own_share(db, principal.user_id, share_id)
    if shared.status in ("draft", "withdrawn"):
        raise ProblemError(409, "thread_closed")
    msgs = await threads.messages(db, shared.id)
    return ThreadOut(
        case_code=shared.case_code,
        thread_public_key=enc(shared.thread_public_key),
        recipients=_recipients(list(await orgs.recipients(db, shared.org_id))),
        messages=[
            MessageOut(
                id=m.id, sender=m.sender,
                body_ct=enc(m.body_ct), wrapped_key=threads.key_for(m, threads.SURVIVOR),
                sent_at=m.sent_at,
            )
            for m in msgs
        ],
    )  # fmt: skip


@router.post(
    "/{share_id}/thread",
    response_model=Posted,
    status_code=201,
    dependencies=[Depends(rate_limit("share_thread", limit=60, window_s=600))],
    summary="Post an encrypted message to the organisation",
)
async def her_post(share_id: uuid.UUID, body: MessageIn, principal: CurrentUser, db: DB) -> Posted:
    shared = await sharing.own_share(db, principal.user_id, share_id)
    msg = await threads.post(
        db,
        shared,
        sender="survivor",
        sender_member_id=None,
        body_ct=dec(body.body_ct, "body_ct", max_len=65_536),
        wrapped_keys={k: dec(v, "wrapped_keys", max_len=KEY_MAX) for k, v in
                      body.wrapped_keys.items()},
    )  # fmt: skip
    return Posted(id=msg.id, sent_at=msg.sent_at)


@plans_router.get("/plans", response_model=list[PlanOut], summary="Organisation plans")
async def list_plans(templates: TemplatesDep, lang: str | None = None) -> list[PlanOut]:
    lg = negotiate(lang)
    return [
        PlanOut(
            id=plan,
            features=sorted(features),
            description=templates.get("advocate", f"plan.{plan}", lg).text,
        )
        for plan, features in PLAN_FEATURES.items()
    ]

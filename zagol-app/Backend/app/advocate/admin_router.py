"""Organisation portal API (SRS FR-ADM-2..6, FR-AIA-1..8; ARCHITECTURE 6). All under `/admin`.

Every `/admin/orgs/{org_id}/...` route needs membership of that org AND a fresh TOTP check on the
session (`require_org_role`). Cases of other orgs, drafts and withdrawn cases are 404. Every
sensitive read, export, status change and decision writes an audit row (`app.advocate.audit`).
AI routes additionally pass `ai_gate` (402/403 without an AI plan).
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Response

from app.advocate import orgs, sharing, threads
from app.advocate.ai_gate import AIGated
from app.advocate.audit import ActorKind, audit, org_audit
from app.advocate.catalogue import referral_directory
from app.advocate.codec import dec, enc
from app.advocate.schemas import (
    ActionOut,
    ActionsOut,
    AdminCaseOut,
    AdminItemOut,
    AdminReferralOut,
    AiCaseIn,
    AiReportIn,
    AiSummaryIn,
    AiTranslateIn,
    AuditOut,
    EvidenceOut,
    InboxEntry,
    MemberIn,
    MemberOut,
    MessageIn,
    MessageOut,
    MfaEnrollOut,
    MfaVerifyIn,
    MfaVerifyOut,
    NoteIn,
    NoteOut,
    Posted,
    PublicKeyIn,
    RecipientOut,
    ReferIn,
    ReferralOption,
    ReferralServiceOut,
    ReportOut,
    StatusIn,
    SubscriptionOut,
    SummaryOut,
    ThreadOut,
    TimelineOut,
    TranslateOut,
    TriageOut,
    TriageSaveIn,
)
from app.advocate.subscriptions import get_subscription, subscription_out
from app.ai.llm import LLMError
from app.ai.reasons import Severity
from app.ai.risk import ItemMeta
from app.ai.router import LLMDep, TemplatesDep
from app.ai.triage import service as ai
from app.auth.deps import DB, SettingsDep, get_resources
from app.auth.rbac import CurrentUser, Principal, require_org_role
from app.auth.tokens import secret_key_bytes
from app.core.errors import ProblemError
from app.core.i18n import Lang, negotiate
from app.core.logging import get_logger
from app.core.ratelimit import rate_limit
from app.core.resources import Resources
from app.db.models import OrgMember, SharedCase

log = get_logger(__name__)
router = APIRouter(prefix="/admin", tags=["admin"])
ResourcesDep = Annotated[Resources, Depends(get_resources)]
Member = Annotated[Principal, Depends(require_org_role())]
Manager = Annotated[Principal, Depends(require_org_role("manager"))]
KEY_MAX = 256
_AI_DEPS = [Depends(rate_limit("admin_ai", limit=60, window_s=600))]


def _actor(p: Principal, org_id: uuid.UUID) -> ActorKind:
    return "admin" if p.roles.org_roles.get(org_id) == "manager" else "advocate"


def _lang(p: Principal) -> Lang:
    return negotiate(p.language)


# ---------------------------------------------------------------- MFA


@router.post(
    "/mfa/enroll",
    response_model=MfaEnrollOut,
    summary="Start TOTP enrolment (admins only; once, unless a super admin resets it)",
)
async def mfa_enroll(principal: CurrentUser, db: DB, settings: SettingsDep) -> MfaEnrollOut:
    e = await orgs.enroll_mfa(
        db, user_id=principal.user_id, roles=principal.roles, secret_key=secret_key_bytes(settings)
    )
    await audit(db, actor_kind="admin", actor_id=principal.user_id, action="admin.mfa.enrolled")
    return MfaEnrollOut(secret=e.secret, otpauth_uri=e.otpauth_uri)


@router.post(
    "/mfa/verify",
    response_model=MfaVerifyOut,
    dependencies=[Depends(rate_limit("admin_mfa", limit=10, window_s=600))],
    summary="Verify a TOTP code; marks this session as MFA-verified",
)
async def mfa_verify(
    body: MfaVerifyIn, principal: CurrentUser, db: DB, settings: SettingsDep
) -> MfaVerifyOut:
    ok = await orgs.verify_mfa(
        db,
        user_id=principal.user_id,
        session_id=principal.session_id,
        roles=principal.roles,
        code=body.code,
        secret_key=secret_key_bytes(settings),
    )
    await audit(
        db, actor_kind="admin", actor_id=principal.user_id, action="admin.mfa.verify",
        outcome="ok" if ok else "failed",
    )  # fmt: skip
    if not ok:
        await db.commit()  # keep the failed-attempt audit row
        raise ProblemError(401, "mfa_invalid", detail="The code is not valid.")
    return MfaVerifyOut(verified=True, valid_for_s=settings.admin_mfa_max_age_s)


# ---------------------------------------------------------------- members


def _member_out(m: OrgMember) -> MemberOut:
    return MemberOut(
        id=m.id, user_id=m.user_id, role=m.role,
        has_public_key=m.public_key is not None, created_at=m.created_at,
    )  # fmt: skip


@router.get("/orgs/{org_id}/members", response_model=list[MemberOut], summary="Org members")
async def members(org_id: uuid.UUID, principal: Member, db: DB) -> list[MemberOut]:
    return [_member_out(m) for m in await orgs.list_members(db, org_id)]


@router.post(
    "/orgs/{org_id}/members", response_model=MemberOut, status_code=201, summary="Add a member"
)
async def add_member(org_id: uuid.UUID, body: MemberIn, principal: Manager, db: DB) -> MemberOut:
    m = await orgs.add_member(db, org_id=org_id, user_id=body.user_id, role=body.role)
    await audit(
        db, actor_kind="admin", actor_id=principal.user_id, action="admin.member.added",
        org_id=org_id, target_kind="org_member", target_id=m.id, role=body.role,
    )  # fmt: skip
    return _member_out(m)


@router.delete(
    "/orgs/{org_id}/members/{member_id}",
    status_code=204,
    summary="Remove a member (their access to shared material ends at once)",
)
async def remove_member(
    org_id: uuid.UUID, member_id: uuid.UUID, principal: Manager, db: DB
) -> Response:
    await orgs.remove_member(db, org_id=org_id, member_id=member_id)
    await audit(
        db, actor_kind="admin", actor_id=principal.user_id, action="admin.member.removed",
        org_id=org_id, target_kind="org_member", target_id=member_id,
    )  # fmt: skip
    return Response(status_code=204)


@router.put(
    "/orgs/{org_id}/members/me/public-key",
    response_model=MemberOut,
    summary="Register your X25519 public key (needed to receive cases)",
)
async def set_my_key(org_id: uuid.UUID, body: PublicKeyIn, principal: Member, db: DB) -> MemberOut:
    key = dec(body.public_key, "public_key", max_len=32, exact=32)
    m = await orgs.set_member_key(db, org_id=org_id, user_id=principal.user_id, public_key=key)
    await audit(
        db, actor_kind=_actor(principal, org_id), actor_id=principal.user_id,
        action="admin.member.key_set", org_id=org_id, target_kind="org_member", target_id=m.id,
    )  # fmt: skip
    return _member_out(m)


@router.get(
    "/orgs/{org_id}/subscription", response_model=SubscriptionOut, summary="Org plan and features"
)
async def subscription(org_id: uuid.UUID, principal: Member, db: DB) -> SubscriptionOut:
    return subscription_out(org_id, await get_subscription(db, org_id))


# ---------------------------------------------------------------- inbox and cases


@router.get(
    "/orgs/{org_id}/inbox",
    response_model=list[InboxEntry],
    summary="Shared cases of this org (filters: status, severity, mode, date)",
)
async def inbox(
    org_id: uuid.UUID,
    principal: Member,
    db: DB,
    status: Literal["received", "in_progress", "referred", "resolved"] | None = None,
    severity: Literal["none", "low", "medium", "high", "critical"] | None = None,
    mode: Literal["anonymous", "identified"] | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    sort: Literal["newest", "severity"] = "newest",
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[InboxEntry]:
    f = sharing.InboxFilters(status, severity, mode, since, until, sort, limit)
    rows = await sharing.inbox(db, org_id, f)
    used = ",".join(k for k in ("status", "severity", "mode", "since", "until") if getattr(f, k))
    await audit(
        db, actor_kind=_actor(principal, org_id), actor_id=principal.user_id,
        action="admin.inbox.read", org_id=org_id, count=len(rows), filters=used or None,
    )  # fmt: skip
    return [
        InboxEntry(
            id=s.id, case_code=s.case_code, mode=s.share_mode,
            status=s.status, severity=s.severity, risk_band=s.risk_band,
            action_ids=list(s.action_ids), items=n, shared_at=s.shared_at,
            status_changed_at=s.status_changed_at,
        )
        for s, n in rows
    ]  # fmt: skip


async def _admin_case(db: DB, shared: SharedCase, me: OrgMember) -> AdminCaseOut:
    directory = referral_directory()
    items = await sharing.case_items(db, shared.id, me.id)
    refs = await sharing.referrals_of(db, shared.id)
    return AdminCaseOut(
        id=shared.id,
        case_code=shared.case_code,
        mode=shared.share_mode,
        status=shared.status,
        allow_referral=shared.allow_referral,
        severity=shared.severity,
        risk_band=shared.risk_band,
        action_ids=list(shared.action_ids),
        triaged_at=shared.triaged_at,
        shared_at=shared.shared_at,
        status_changed_at=shared.status_changed_at,
        thread_public_key=enc(shared.thread_public_key),
        my_member_id=me.id,
        recipients=[
            RecipientOut(member_id=m.id, public_key=enc(m.public_key or b""))
            for m in await orgs.recipients(db, shared.org_id)
        ],
        items=[
            AdminItemOut(
                id=i.id, kind=i.kind, mime=i.mime, size_bytes=i.size_bytes,
                captured_at=i.captured_at, category=i.category, severity=i.severity,
                reason_codes=list(i.reason_codes), item_hash=i.item_hash,
                wrapped_key=enc(k) if k else None,
            )
            for i, k in items
        ],
        referrals=[
            AdminReferralOut(
                referral_id=r.referral_id,
                name=directory[r.referral_id].name if r.referral_id in directory else r.referral_id,
                referred_at=r.referred_at,
            )
            for r in refs
        ],
    )  # fmt: skip


@router.get(
    "/orgs/{org_id}/cases/{case_id}", response_model=AdminCaseOut, summary="Case view (audited)"
)
async def case_view(
    org_id: uuid.UUID, case_id: uuid.UUID, principal: Member, db: DB
) -> AdminCaseOut:
    shared = await sharing.visible_case(db, org_id, case_id)
    me = await orgs.member_of(db, org_id, principal.user_id)
    await audit(
        db, actor_kind=_actor(principal, org_id), actor_id=principal.user_id,
        action="admin.case.read", org_id=org_id, target_kind="shared_case", target_id=shared.id,
    )  # fmt: skip
    return await _admin_case(db, shared, me)


@router.get(
    "/orgs/{org_id}/cases/{case_id}/items/{item_id}/blob",
    summary="Download one item's ciphertext (audited export; decrypt in the browser)",
    responses={200: {"content": {"application/octet-stream": {}}}},
)
async def item_blob(
    org_id: uuid.UUID,
    case_id: uuid.UUID,
    item_id: uuid.UUID,
    principal: Member,
    db: DB,
    settings: SettingsDep,
    resources: ResourcesDep,
) -> Response:
    shared = await sharing.visible_case(db, org_id, case_id)
    me = await orgs.member_of(db, org_id, principal.user_id)
    data = await sharing.item_blob(
        db, resources.s3, settings.s3_bucket, shared=shared, item_id=item_id, member_id=me.id
    )
    await audit(
        db, actor_kind=_actor(principal, org_id), actor_id=principal.user_id,
        action="admin.item.export", org_id=org_id, target_kind="shared_case", target_id=shared.id,
        item_id=str(item_id),
    )  # fmt: skip
    return Response(
        content=data, media_type="application/octet-stream", headers={"Cache-Control": "no-store"}
    )


@router.patch(
    "/orgs/{org_id}/cases/{case_id}/status", response_model=AdminCaseOut, summary="Set status"
)
async def set_status(
    org_id: uuid.UUID, case_id: uuid.UUID, body: StatusIn, principal: Member, db: DB
) -> AdminCaseOut:
    shared = await sharing.visible_case(db, org_id, case_id, for_update=True)
    me = await orgs.member_of(db, org_id, principal.user_id)
    previous = await sharing.set_status(db, shared, body.status)
    await audit(
        db, actor_kind=_actor(principal, org_id), actor_id=principal.user_id,
        action="admin.case.status", org_id=org_id, target_kind="shared_case", target_id=shared.id,
        from_status=previous, status=body.status,
    )  # fmt: skip
    return await _admin_case(db, shared, me)


@router.put(
    "/orgs/{org_id}/cases/{case_id}/triage",
    response_model=AdminCaseOut,
    summary="Save the advocate's triage decision (severity, band, catalogue action ids)",
)
async def save_triage(
    org_id: uuid.UUID, case_id: uuid.UUID, body: TriageSaveIn, principal: Member, db: DB
) -> AdminCaseOut:
    shared = await sharing.visible_case(db, org_id, case_id, for_update=True)
    me = await orgs.member_of(db, org_id, principal.user_id)
    await sharing.save_triage(
        db, shared, severity=body.severity, risk_band=body.risk_band, action_ids=body.action_ids
    )
    await audit(
        db, actor_kind=_actor(principal, org_id), actor_id=principal.user_id,
        action="admin.case.triage", org_id=org_id, target_kind="shared_case", target_id=shared.id,
        severity=body.severity, risk_band=body.risk_band, actions=",".join(shared.action_ids),
    )  # fmt: skip
    return await _admin_case(db, shared, me)


@router.get(
    "/orgs/{org_id}/cases/{case_id}/notes", response_model=list[NoteOut], summary="Internal notes"
)
async def notes(org_id: uuid.UUID, case_id: uuid.UUID, principal: Member, db: DB) -> list[NoteOut]:
    shared = await sharing.visible_case(db, org_id, case_id)
    me = await orgs.member_of(db, org_id, principal.user_id)
    rows = await sharing.list_notes(db, shared.id)
    await audit(
        db, actor_kind=_actor(principal, org_id), actor_id=principal.user_id,
        action="admin.notes.read", org_id=org_id, target_kind="shared_case", target_id=shared.id,
        count=len(rows),
    )  # fmt: skip
    return [
        NoteOut(
            id=n.id, author_member_id=n.author_member_id, body_ct=enc(n.body_ct),
            wrapped_key=n.wrapped_keys.get(str(me.id)), created_at=n.created_at,
        )
        for n in rows
    ]  # fmt: skip


@router.post(
    "/orgs/{org_id}/cases/{case_id}/notes",
    response_model=NoteOut,
    status_code=201,
    summary="Add an internal note (encrypted to org members; she does not see notes)",
)
async def add_note(
    org_id: uuid.UUID, case_id: uuid.UUID, body: NoteIn, principal: Member, db: DB
) -> NoteOut:
    shared = await sharing.visible_case(db, org_id, case_id)
    me = await orgs.member_of(db, org_id, principal.user_id)
    note = await sharing.add_note(
        db,
        shared,
        author=me,
        body_ct=dec(body.body_ct, "body_ct", max_len=65_536),
        wrapped_keys={k: dec(v, "wrapped_keys", max_len=KEY_MAX) for k, v in
                      body.wrapped_keys.items()},
    )  # fmt: skip
    await audit(
        db, actor_kind=_actor(principal, org_id), actor_id=principal.user_id,
        action="admin.note.added", org_id=org_id, target_kind="shared_case", target_id=shared.id,
    )  # fmt: skip
    return NoteOut(
        id=note.id, author_member_id=me.id, body_ct=body.body_ct,
        wrapped_key=note.wrapped_keys.get(str(me.id)), created_at=note.created_at,
    )  # fmt: skip


@router.get(
    "/orgs/{org_id}/cases/{case_id}/thread",
    response_model=ThreadOut,
    summary="Case thread with her (ciphertext; anonymous cases show the case code only)",
)
async def thread(org_id: uuid.UUID, case_id: uuid.UUID, principal: Member, db: DB) -> ThreadOut:
    shared = await sharing.visible_case(db, org_id, case_id)
    me = await orgs.member_of(db, org_id, principal.user_id)
    msgs = await threads.messages(db, shared.id)
    await audit(
        db, actor_kind=_actor(principal, org_id), actor_id=principal.user_id,
        action="admin.thread.read", org_id=org_id, target_kind="shared_case", target_id=shared.id,
        count=len(msgs),
    )  # fmt: skip
    return ThreadOut(
        case_code=shared.case_code,
        thread_public_key=enc(shared.thread_public_key),
        recipients=[
            RecipientOut(member_id=m.id, public_key=enc(m.public_key or b""))
            for m in await orgs.recipients(db, org_id)
        ],
        messages=[
            MessageOut(
                id=m.id, sender=m.sender,
                body_ct=enc(m.body_ct), wrapped_key=threads.key_for(m, str(me.id)),
                sent_at=m.sent_at,
            )
            for m in msgs
        ],
    )  # fmt: skip


@router.post(
    "/orgs/{org_id}/cases/{case_id}/thread",
    response_model=Posted,
    status_code=201,
    summary="Reply to her (encrypt to the thread key and to org members)",
)
async def thread_post(
    org_id: uuid.UUID, case_id: uuid.UUID, body: MessageIn, principal: Member, db: DB
) -> Posted:
    shared = await sharing.visible_case(db, org_id, case_id)
    me = await orgs.member_of(db, org_id, principal.user_id)
    msg = await threads.post(
        db,
        shared,
        sender="advocate",
        sender_member_id=me.id,
        body_ct=dec(body.body_ct, "body_ct", max_len=65_536),
        wrapped_keys={k: dec(v, "wrapped_keys", max_len=KEY_MAX) for k, v in
                      body.wrapped_keys.items()},
    )  # fmt: skip
    await audit(
        db, actor_kind=_actor(principal, org_id), actor_id=principal.user_id,
        action="admin.thread.posted", org_id=org_id, target_kind="shared_case",
        target_id=shared.id,
    )  # fmt: skip
    return Posted(id=msg.id, sent_at=msg.sent_at)


# ---------------------------------------------------------------- referrals and audit


@router.get(
    "/orgs/{org_id}/referrals",
    response_model=list[ReferralServiceOut],
    summary="Referral directory (reviewed file; unverified entries are flagged)",
)
async def referrals(
    org_id: uuid.UUID, principal: Member, templates: TemplatesDep, kind: str | None = None
) -> list[ReferralServiceOut]:
    note = templates.get("advocate", "referral_unverified", _lang(principal)).text
    return [
        ReferralServiceOut(
            id=e.id, name=e.name, kind=e.kind, region=e.region, contact=e.contact,
            languages=list(e.languages), verified=e.verified,
            note=None if e.verified else note,
        )
        for e in referral_directory().values()
        if kind is None or e.kind == kind
    ]  # fmt: skip


@router.post(
    "/orgs/{org_id}/cases/{case_id}/refer",
    response_model=AdminCaseOut,
    summary="Record a referral (needs her consent flag; nothing is sent automatically)",
)
async def refer(
    org_id: uuid.UUID, case_id: uuid.UUID, body: ReferIn, principal: Member, db: DB
) -> AdminCaseOut:
    shared = await sharing.visible_case(db, org_id, case_id, for_update=True)
    me = await orgs.member_of(db, org_id, principal.user_id)
    try:
        await sharing.refer(db, shared, referral_id=body.referral_id, member_id=me.id)
    except ProblemError as exc:
        await audit(
            db, actor_kind=_actor(principal, org_id), actor_id=principal.user_id,
            action="admin.case.refer_denied", org_id=org_id, target_kind="shared_case",
            target_id=shared.id, outcome=exc.code,
        )  # fmt: skip
        await db.commit()
        raise
    await audit(
        db, actor_kind=_actor(principal, org_id), actor_id=principal.user_id,
        action="admin.case.referred", org_id=org_id, target_kind="shared_case",
        target_id=shared.id, referral_id=body.referral_id,
    )  # fmt: skip
    return await _admin_case(db, shared, me)


@router.get(
    "/orgs/{org_id}/audit",
    response_model=list[AuditOut],
    summary="Audit trail of this organisation (managers; no content)",
)
async def audit_trail(
    org_id: uuid.UUID,
    principal: Manager,
    db: DB,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    before: datetime | None = None,
    action: str | None = Query(default=None, max_length=64, pattern=r"^[a-z][a-z0-9_.]*$"),
) -> list[AuditOut]:
    rows = await org_audit(db, org_id, limit=limit, before=before, action_prefix=action)
    await audit(
        db, actor_kind="admin", actor_id=principal.user_id, action="admin.audit.read",
        org_id=org_id, count=len(rows),
    )  # fmt: skip
    return [
        AuditOut(
            id=r.id, at=r.at, actor_kind=r.actor_kind,
            actor_id=None if r.actor_kind == "user" else r.actor_id,  # never her account
            action=r.action, target_kind=r.target_kind, target_id=r.target_id, meta=r.meta,
        )
        for r in rows
    ]  # fmt: skip


# ---------------------------------------------------------------- admin AI (gated)


async def _ai_context(
    db: DB, org_id: uuid.UUID, case_id: uuid.UUID, refs: Sequence[uuid.UUID]
) -> tuple[SharedCase, ai.CaseContext]:
    shared = await sharing.visible_case(db, org_id, case_id)
    items = await sharing.items_of(db, shared.id)
    known = {i.id for i in items}
    if not set(refs) <= known:
        raise ProblemError(422, "unknown_item_ref")
    metas = [
        ItemMeta(
            at=i.captured_at or i.created_at,
            severity=Severity[(i.severity or "none").upper()],
            reason_codes=frozenset(i.reason_codes),
        )
        for i in items
    ]
    ctx = ai.CaseContext(
        share_mode=shared.share_mode,  # type: ignore[arg-type]
        case_code=shared.case_code,
        items=metas,
        item_hashes={str(i.id): i.item_hash for i in items},
    )
    return shared, ctx


def _texts(body: AiCaseIn) -> list[ai.Text]:
    return [ai.Text(str(t.ref), t.text) for t in body.texts]


def _actions(templates: TemplatesDep, lang: Lang, ids: Sequence[str]) -> list[ActionOut]:
    return [ActionOut(id=a, title=templates.get("advocate", f"action.{a}", lang).text) for a in ids]


def _options(ids: Sequence[str]) -> list[ReferralOption]:
    d = referral_directory()
    return [
        ReferralOption(id=i, name=d[i].name, kind=d[i].kind, verified=d[i].verified) for i in ids
    ]


async def _ai_audit(
    db: DB, p: Principal, org_id: uuid.UUID, shared: SharedCase, feature: str, **meta: object
) -> None:
    await audit(
        db, actor_kind=_actor(p, org_id), actor_id=p.user_id, action=f"admin.ai.{feature}",
        org_id=org_id, target_kind="shared_case", target_id=shared.id, feature=feature,
        **meta,  # type: ignore[arg-type]
    )  # fmt: skip


def _unavailable() -> ProblemError:
    return ProblemError(
        503, "ai_unavailable", detail="The AI service is not available. Try again later."
    )


@router.post(
    "/orgs/{org_id}/ai/triage",
    response_model=TriageOut,
    dependencies=_AI_DEPS,
    summary="AI triage suggestion (Pro/Enterprise). Not saved; use PUT .../triage to decide",
)
async def ai_triage(
    org_id: uuid.UUID, body: AiCaseIn, principal: AIGated, db: DB, llm: LLMDep,
    templates: TemplatesDep,
) -> TriageOut:  # fmt: skip
    shared, ctx = await _ai_context(db, org_id, body.case_id, [t.ref for t in body.texts])
    r = await ai.triage(llm, ctx, _texts(body), body.names_to_hide)
    lang = _lang(principal)
    await _ai_audit(
        db, principal, org_id, shared, "triage", items=len(body.texts), redacted=r.redacted,
        degraded=r.degraded, severity=r.severity, risk_band=r.risk_band,
    )  # fmt: skip
    label = templates.get("advocate", "ai_label", lang).text
    if r.degraded:
        label += " " + templates.get("advocate", "ai_degraded", lang).text
    return TriageOut(
        label=label, redacted=r.redacted, degraded=r.degraded, prompt_version=r.prompt_version,
        severity=r.severity, risk_band=r.risk_band, reason=r.reason,
        key_item_refs=r.key_item_refs, actions=_actions(templates, lang, r.action_ids),
        referral_options=_options(r.referral_ids),
        needs_urgent_attention=r.needs_urgent_attention,
    )  # fmt: skip


@router.post(
    "/orgs/{org_id}/ai/summarize",
    response_model=SummaryOut,
    dependencies=_AI_DEPS,
    summary="Neutral case summary suggestion (Pro/Enterprise)",
)
async def ai_summarize(
    org_id: uuid.UUID, body: AiSummaryIn, principal: AIGated, db: DB, llm: LLMDep,
    templates: TemplatesDep,
) -> SummaryOut:  # fmt: skip
    shared, ctx = await _ai_context(db, org_id, body.case_id, [t.ref for t in body.texts])
    try:
        r = await ai.summarize(llm, ctx, _texts(body), body.names_to_hide, body.lang)
    except LLMError:
        raise _unavailable() from None
    await _ai_audit(
        db, principal, org_id, shared, "summarize", items=len(body.texts), redacted=r.redacted,
        lang=body.lang,
    )  # fmt: skip
    return SummaryOut(
        label=templates.get("advocate", "ai_label", _lang(principal)).text, redacted=r.redacted,
        prompt_version=r.prompt_version, problem=r.problem, key_evidence=r.key_evidence,
        situation=r.situation,
    )  # fmt: skip


@router.post(
    "/orgs/{org_id}/ai/actions",
    response_model=ActionsOut,
    dependencies=_AI_DEPS,
    summary="Suggested next steps from the fixed catalogue, with referral options",
)
async def ai_actions(
    org_id: uuid.UUID, body: AiCaseIn, principal: AIGated, db: DB, llm: LLMDep,
    templates: TemplatesDep,
) -> ActionsOut:  # fmt: skip
    shared, ctx = await _ai_context(db, org_id, body.case_id, [t.ref for t in body.texts])
    r = await ai.suggest_actions(llm, ctx, _texts(body), body.names_to_hide)
    lang = _lang(principal)
    await _ai_audit(
        db, principal, org_id, shared, "actions", items=len(body.texts), redacted=r.redacted,
        degraded=r.degraded,
    )  # fmt: skip
    label = templates.get("advocate", "ai_label", lang).text
    if r.degraded:
        label += " " + templates.get("advocate", "ai_degraded", lang).text
    return ActionsOut(
        label=label, redacted=r.redacted, degraded=r.degraded, prompt_version=r.prompt_version,
        actions=_actions(templates, lang, r.action_ids), referral_options=_options(r.referral_ids),
    )  # fmt: skip


@router.post(
    "/orgs/{org_id}/ai/draft-report",
    response_model=ReportOut,
    dependencies=_AI_DEPS,
    summary="DRAFT report for police or legal aid (EN/AM); evidence hashes from the server",
)
async def ai_draft_report(
    org_id: uuid.UUID, body: AiReportIn, principal: AIGated, db: DB, llm: LLMDep,
    templates: TemplatesDep,
) -> ReportOut:  # fmt: skip
    shared, ctx = await _ai_context(db, org_id, body.case_id, [t.ref for t in body.texts])
    try:
        r = await ai.draft_report(
            llm, ctx, _texts(body), body.names_to_hide, body.lang, body.audience
        )
    except LLMError:
        raise _unavailable() from None
    await _ai_audit(
        db, principal, org_id, shared, "draft_report", items=len(body.texts),
        redacted=r.redacted, lang=body.lang,
    )  # fmt: skip
    return ReportOut(
        label=templates.get("advocate", "draft_label", _lang(principal)).text,
        redacted=r.redacted, prompt_version=r.prompt_version, lang=r.lang, facts=r.facts,
        timeline=[TimelineOut(when=w, what=x) for w, x in r.timeline],
        evidence=[EvidenceOut(ref=e.ref, sha256=e.sha256, note=e.note) for e in r.evidence],
        requested_action=r.requested_action, confirm_count=r.confirm_count,
        needs_native_review=r.lang != "en",
    )  # fmt: skip


@router.post(
    "/orgs/{org_id}/ai/translate",
    response_model=TranslateOut,
    dependencies=_AI_DEPS,
    summary="Faithful translation (am/om/ti/en); placeholders must survive",
)
async def ai_translate(
    org_id: uuid.UUID, body: AiTranslateIn, principal: AIGated, db: DB, llm: LLMDep,
    templates: TemplatesDep,
) -> TranslateOut:  # fmt: skip
    shared, ctx = await _ai_context(db, org_id, body.case_id, [])
    try:
        r = await ai.translate(
            llm, ctx, body.text, body.names_to_hide, body.source_lang, body.target_lang
        )
    except (LLMError, ai.PlaceholderMismatchError):
        raise _unavailable() from None
    await _ai_audit(
        db, principal, org_id, shared, "translate", redacted=r.redacted, lang=body.target_lang
    )
    return TranslateOut(
        label=templates.get("advocate", "translation_label", _lang(principal)).text,
        redacted=r.redacted, prompt_version=r.prompt_version, translation=r.translation,
        uncertain_terms=r.uncertain_terms, needs_native_review=r.needs_native_review,
    )  # fmt: skip

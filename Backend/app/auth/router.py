"""Auth and account endpoints (`/api/v1/auth/*`, `/api/v1/me*`)."""

from __future__ import annotations

import time
import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Body, Depends, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, update

from app.auth import consent as consent_svc
from app.auth import service, sessions
from app.auth.deps import DB, RedisDep, SettingsDep, get_resources
from app.auth.keybag import KeyBagIn, KeyBagOut, KeySlot
from app.auth.otp import AttemptLimiter, LockedError, OtpService, normalize_phone
from app.auth.rbac import CurrentUser
from app.auth.telegram_login import TelegramAuthError, verify_login
from app.auth.tokens import (
    csrf_token,
    identifier_hash,
    pepper_bytes,
    safe_equal,
    secret_key_bytes,
)
from app.core.audit import record as audit
from app.core.errors import ProblemError
from app.core.i18n import Lang, TemplateCatalog
from app.core.logging import get_logger
from app.core.ratelimit import rate_limit
from app.core.resources import Resources
from app.db.models import AuthIdentity, KeyBag, Session, User

log = get_logger(__name__)
router = APIRouter(tags=["auth"])

# ---------------------------------------------------------------- schemas


class MeOut(BaseModel):
    id: uuid.UUID
    pseudonym: str
    tier: int
    language: Lang
    login_kinds: list[str]
    created_at: datetime


class MePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pseudonym: str | None = Field(
        default=None, min_length=2, max_length=40, pattern=r"^[\w\- .\u1200-\u137F]+$"
    )
    language: Lang | None = None


class TelegramLoginIn(BaseModel):
    """Telegram Login Widget payload, passed through unchanged for signature checking."""

    model_config = ConfigDict(extra="allow")
    id: int
    auth_date: int
    hash: str = Field(min_length=64, max_length=64)


class OtpRequestIn(BaseModel):
    phone: str = Field(min_length=8, max_length=24)
    language: Lang = "en"


class OtpRequestOut(BaseModel):
    sent: bool
    expires_in: int


class OtpVerifyIn(BaseModel):
    phone: str = Field(min_length=8, max_length=24)
    code: str = Field(pattern=r"^\d{6}$")


class CodeRegisterIn(BaseModel):
    secret: str = Field(min_length=43, max_length=88, description="base64url, 32-64 bytes")
    language: Lang = "en"


class CodeRegisterOut(MeOut):
    account_code: str = Field(description="Shown once. The server keeps only its HMAC.")


class CodeLoginIn(BaseModel):
    account_code: str = Field(min_length=16, max_length=24)
    secret: str = Field(min_length=43, max_length=88)


class SessionOut(BaseModel):
    id: uuid.UUID
    device_label: str | None
    created_at: datetime
    last_seen_at: datetime
    current: bool


class ConsentIn(BaseModel):
    purpose: consent_svc.Purpose
    granted: bool


class ConsentsOut(BaseModel):
    granted: list[str]
    available: list[str]


class DeleteMeIn(BaseModel):
    confirm: Literal[True]


# ---------------------------------------------------------------- helpers


def _locked(exc: LockedError) -> ProblemError:
    return ProblemError(
        429,
        "too_many_attempts",
        headers={"Retry-After": str(exc.retry_after_s)},
        extra={"retry_after": exc.retry_after_s},
    )


async def _me(db: DB, user: User) -> MeOut:
    kinds = sorted(
        set(
            (
                await db.execute(select(AuthIdentity.kind).where(AuthIdentity.user_id == user.id))
            ).scalars()
        )
    )
    return MeOut(
        id=user.id,
        pseudonym=user.pseudonym,
        tier=user.tier,
        language=user.language,
        login_kinds=kinds,
        created_at=user.created_at,
    )


async def _login(
    request: Request, response: Response, db: DB, settings: SettingsDep, user: User, kind: str
) -> MeOut:
    issued = await sessions.create(
        db, user.id, key=secret_key_bytes(settings), settings=settings,
        ua=request.headers.get("user-agent"),
    )  # fmt: skip
    sessions.set_cookies(response, issued, secure=settings.app_env == "prod")
    await audit(db, actor_kind="user", actor_id=user.id, action="auth.login", meta={"kind": kind})
    await db.refresh(user)
    return await _me(db, user)


def _otp(redis: RedisDep, settings: SettingsDep) -> OtpService:
    return OtpService(
        redis,
        key=secret_key_bytes(settings),
        ttl_s=settings.otp_ttl_s,
        attempts=AttemptLimiter(
            redis, max_attempts=settings.otp_max_attempts, lock_s=settings.login_lock_s
        ),
    )


Otp = Annotated[OtpService, Depends(_otp)]

# ---------------------------------------------------------------- login paths


@router.post(
    "/auth/telegram",
    response_model=MeOut,
    summary="Sign in with Telegram Login",
    description="Verifies the widget payload (HMAC and freshness). Each payload works once.",
    dependencies=[Depends(rate_limit("auth-telegram", limit=10, window_s=60))],
)
async def telegram_login(
    body: TelegramLoginIn,
    request: Request,
    response: Response,
    db: DB,
    redis: RedisDep,
    settings: SettingsDep,
) -> MeOut:
    payload: dict[str, Any] = body.model_dump(exclude_none=True)
    try:
        auth = verify_login(
            payload,
            settings.telegram_bot_token.get_secret_value(),
            now=int(time.time()),
            max_age_s=settings.telegram_login_max_age_s,
        )
    except TelegramAuthError as exc:
        raise ProblemError(401, exc.code) from None
    marker = identifier_hash(pepper_bytes(settings), "tg-login", auth.signature).hex()
    if not await redis.set(
        f"tglogin:{marker}", b"1", nx=True, ex=settings.telegram_login_max_age_s
    ):
        raise ProblemError(401, "telegram_replayed")
    user, _ = await service.find_or_create(
        db, kind="telegram",
        ident_hash=identifier_hash(pepper_bytes(settings), "telegram", str(auth.telegram_id)),
    )  # fmt: skip
    return await _login(request, response, db, settings, user, "telegram")


@router.post(
    "/auth/otp/request",
    response_model=OtpRequestOut,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Send a one-time code by SMS",
    description="Same response whether or not the number has an account.",
    dependencies=[Depends(rate_limit("auth-otp-req", limit=5, window_s=600))],
)
async def otp_request(
    body: OtpRequestIn, request: Request, otp: Otp, settings: SettingsDep
) -> OtpRequestOut:
    try:
        phone = normalize_phone(body.phone)
    except ValueError:
        raise ProblemError(422, "invalid_phone") from None
    subject = identifier_hash(pepper_bytes(settings), "phone", phone).hex()
    limiter = request.app.state.rate_limiter
    per_phone = await limiter.hit("otp-phone", subject, limit=3, window_s=3600)
    if not per_phone.allowed:
        raise _locked(LockedError(per_phone.retry_after_s))
    try:
        code = await otp.issue(subject)
    except LockedError as exc:
        raise _locked(exc) from None
    catalog: TemplateCatalog = request.app.state.templates
    text = catalog.get("auth", "otp_sms", body.language, code=code,
                       minutes=settings.otp_ttl_s // 60).text  # fmt: skip
    await request.app.state.sms_provider.send(phone, text)
    return OtpRequestOut(sent=True, expires_in=settings.otp_ttl_s)


@router.post(
    "/auth/otp/verify",
    response_model=MeOut,
    summary="Verify the SMS code and sign in",
    description="Five wrong codes lock the number for 15 minutes.",
    dependencies=[Depends(rate_limit("auth-otp-verify", limit=10, window_s=600))],
)
async def otp_verify(
    body: OtpVerifyIn,
    request: Request,
    response: Response,
    db: DB,
    otp: Otp,
    settings: SettingsDep,
) -> MeOut:
    try:
        phone = normalize_phone(body.phone)
    except ValueError:
        raise ProblemError(422, "invalid_phone") from None
    ident = identifier_hash(pepper_bytes(settings), "phone", phone)
    try:
        ok = await otp.verify(ident.hex(), body.code)
    except LockedError as exc:
        raise _locked(exc) from None
    if not ok:
        raise ProblemError(401, "invalid_code")
    user, _ = await service.find_or_create(db, kind="phone", ident_hash=ident)
    return await _login(request, response, db, settings, user, "phone")


@router.post(
    "/auth/code/register",
    response_model=CodeRegisterOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create a code-only account (no phone, no email)",
    description="The client derives `secret` from her PIN/phrase; the server stores argon2id.",
    dependencies=[Depends(rate_limit("auth-code-reg", limit=5, window_s=3600))],
)
async def code_register(
    body: CodeRegisterIn, request: Request, response: Response, db: DB, settings: SettingsDep
) -> CodeRegisterOut:
    try:
        secret = service.decode_secret(body.secret)
    except ValueError:
        raise ProblemError(422, "invalid_secret") from None
    acct = await service.register_code_account(
        db, pepper=pepper_bytes(settings), secret=secret,
        profile=settings.argon2_profile, language=body.language,
    )  # fmt: skip
    me = await _login(request, response, db, settings, acct.user, "code")
    return CodeRegisterOut(**me.model_dump(), account_code=acct.account_code)


@router.post(
    "/auth/code/login",
    response_model=MeOut,
    summary="Sign in with account code and client-derived secret",
    dependencies=[Depends(rate_limit("auth-code-login", limit=10, window_s=600))],
)
async def code_login(
    body: CodeLoginIn,
    request: Request,
    response: Response,
    db: DB,
    otp: Otp,
    settings: SettingsDep,
) -> MeOut:
    try:
        code = service.normalize_account_code(body.account_code)
        secret = service.decode_secret(body.secret)
    except ValueError:
        raise ProblemError(401, "invalid_credentials") from None
    subject = identifier_hash(pepper_bytes(settings), "code", code).hex()
    try:
        await otp.attempts.check("code", subject)
    except LockedError as exc:
        raise _locked(exc) from None
    user = await service.code_login(
        db, pepper=pepper_bytes(settings), account_code=code, secret=secret,
        profile=settings.argon2_profile,
    )  # fmt: skip
    if user is None:
        await otp.attempts.fail("code", subject)
        raise ProblemError(401, "invalid_credentials")
    await otp.attempts.reset("code", subject)
    return await _login(request, response, db, settings, user, "code")


# ---------------------------------------------------------------- session lifecycle


@router.post(
    "/auth/refresh",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Rotate session tokens",
    description=(
        "Uses the refresh cookie and the CSRF header. Issues new access and refresh tokens. "
        "Reusing an old refresh token revokes the session."
    ),
    dependencies=[Depends(rate_limit("auth-refresh", limit=30, window_s=600))],
)
async def refresh(request: Request, response: Response, db: DB, settings: SettingsDep) -> None:
    token = request.cookies.get(sessions.REFRESH_COOKIE)
    if not token:
        raise ProblemError(401, "unauthenticated")
    key = secret_key_bytes(settings)
    try:
        issued = await sessions.rotate(db, token, key=key, settings=settings)
    except sessions.SessionError as exc:
        if exc.code == "refresh_reused":
            await db.commit()  # keep the revocation
            log.warning("refresh_token_reused")
        raise ProblemError(401, exc.code) from None
    sent = request.headers.get(sessions.CSRF_HEADER, "")
    if not (sent and safe_equal(sent, csrf_token(key, issued.session_id))):
        raise ProblemError(403, "csrf_failed")  # rolls the rotation back
    sessions.set_cookies(response, issued, secure=settings.app_env == "prod")


@router.post("/auth/logout", status_code=204, summary="Sign out of this device")
async def logout(principal: CurrentUser, response: Response, db: DB, settings: SettingsDep) -> None:
    await sessions.revoke(db, principal.user_id, principal.session_id)
    sessions.clear_cookies(response, secure=settings.app_env == "prod")


@router.post("/auth/logout-all", status_code=204, summary="Sign out of every device")
async def logout_all(
    principal: CurrentUser, response: Response, db: DB, settings: SettingsDep
) -> None:
    n = await sessions.revoke_all(db, principal.user_id)
    await audit(db, actor_kind="user", actor_id=principal.user_id, action="auth.logout_all",
                meta={"sessions": n})  # fmt: skip
    sessions.clear_cookies(response, secure=settings.app_env == "prod")


@router.post(
    "/auth/panic",
    status_code=204,
    summary="Panic: sign out everywhere now",
    description=(
        "Revokes every session. Deletes no data: her vault stays recoverable (FR-SAF-5); "
        "the client wipes its local copy."
    ),
)
async def panic(principal: CurrentUser, response: Response, db: DB, settings: SettingsDep) -> None:
    await sessions.revoke_all(db, principal.user_id)
    await audit(db, actor_kind="user", actor_id=principal.user_id, action="auth.panic")
    sessions.clear_cookies(response, secure=settings.app_env == "prod")


@router.get("/me/sessions", response_model=list[SessionOut], summary="List active sessions")
async def list_sessions(principal: CurrentUser, db: DB) -> list[SessionOut]:
    rows = (
        await db.execute(
            select(Session)
            .where(Session.user_id == principal.user_id, Session.revoked_at.is_(None))
            .order_by(Session.created_at.desc())
        )
    ).scalars()
    return [
        SessionOut(id=s.id, device_label=s.device_label, created_at=s.created_at,
                   last_seen_at=s.last_seen_at, current=s.id == principal.session_id)
        for s in rows
    ]  # fmt: skip


@router.delete("/me/sessions/{session_id}", status_code=204, summary="Revoke one session")
async def revoke_session(session_id: uuid.UUID, principal: CurrentUser, db: DB) -> None:
    if not await sessions.revoke(db, principal.user_id, session_id):
        raise ProblemError(404, "not_found")


# ---------------------------------------------------------------- profile and deletion


@router.get("/me", response_model=MeOut, summary="Current account")
async def get_me(principal: CurrentUser, db: DB) -> MeOut:
    user = await db.get(User, principal.user_id)
    if user is None:
        raise ProblemError(401, "unauthenticated")
    return await _me(db, user)


@router.patch("/me", response_model=MeOut, summary="Update pseudonym or language")
async def patch_me(body: MePatch, principal: CurrentUser, db: DB) -> MeOut:
    values = body.model_dump(exclude_none=True)
    if values:
        await db.execute(update(User).where(User.id == principal.user_id).values(**values))
    user = await db.get(User, principal.user_id, populate_existing=True)
    if user is None:
        raise ProblemError(401, "unauthenticated")
    return await _me(db, user)


@router.delete(
    "/me",
    status_code=204,
    summary="Delete account and all data",
    description=(
        "Deletes every stored blob, linked channel and row that belongs to her. Audit entries "
        "keep only her pseudonymous id. Cannot be undone."
    ),
)
async def delete_me(
    principal: CurrentUser,
    response: Response,
    request: Request,
    db: DB,
    settings: SettingsDep,
    resources: Annotated[Resources, Depends(get_resources)],
    body: Annotated[DeleteMeIn, Body()],
) -> None:
    hooks: list[service.DeletionHook] = getattr(request.app.state, "deletion_hooks", [])
    try:
        removed = await service.delete_account(
            db, principal.user_id,
            blob_targets=[(resources.s3, b) for b in (settings.s3_bucket, settings.s3_id_bucket)],
            hooks=hooks,
        )  # fmt: skip
    except Exception as exc:  # storage or hook failure: nothing is deleted from the DB
        log.error("account_delete_failed", exc_type=type(exc).__name__)
        raise ProblemError(503, "delete_failed", detail="Nothing was deleted. Try again.") from None
    await audit(db, actor_kind="user", actor_id=principal.user_id, action="account.delete",
                meta={"blobs": removed})  # fmt: skip
    sessions.clear_cookies(response, secure=settings.app_env == "prod")


# ---------------------------------------------------------------- key bag


def _bag_out(bag: KeyBag) -> KeyBagOut:
    return KeyBagOut(
        primary=KeySlot(public_key=bag.public_key, wrapped_private_key=bag.wrapped_private_key,
                        kdf_params=bag.kdf_params),
        alternate=KeySlot(public_key=bag.alt_public_key,
                          wrapped_private_key=bag.alt_wrapped_private_key,
                          kdf_params=bag.alt_kdf_params),
        recovery_wrapped_private_key=bag.recovery_wrapped_private_key,
        version=bag.version,
    )  # fmt: skip


@router.get("/me/keybag", response_model=KeyBagOut, summary="Get her wrapped keys")
async def get_keybag(principal: CurrentUser, db: DB) -> KeyBagOut:
    bag = await db.get(KeyBag, principal.user_id)
    if bag is None:
        raise ProblemError(404, "keybag_missing")
    return _bag_out(bag)


@router.put(
    "/me/keybag",
    response_model=KeyBagOut,
    summary="Create or replace her wrapped keys",
    description="Both slots are required and have the same shape. 409 on a version mismatch.",
)
async def put_keybag(body: KeyBagIn, principal: CurrentUser, db: DB) -> KeyBagOut:
    bag = await db.get(KeyBag, principal.user_id, with_for_update=True)
    current = bag.version if bag else 0
    if body.expected_version != current:
        raise ProblemError(409, "keybag_version_conflict", extra={"version": current})
    values: dict[str, Any] = {
        "public_key": body.primary.public_key,
        "wrapped_private_key": body.primary.wrapped_private_key,
        "kdf_params": body.primary.kdf_params.model_dump(),
        "alt_public_key": body.alternate.public_key,
        "alt_wrapped_private_key": body.alternate.wrapped_private_key,
        "alt_kdf_params": body.alternate.kdf_params.model_dump(),
        "recovery_wrapped_private_key": body.recovery_wrapped_private_key,
        "version": current + 1,
    }
    if bag is None:
        bag = KeyBag(user_id=principal.user_id, **values)
        db.add(bag)
    else:
        for k, v in values.items():
            setattr(bag, k, v)
    await db.flush()
    await audit(db, actor_kind="user", actor_id=principal.user_id, action="keybag.put",
                meta={"version": current + 1})  # fmt: skip
    return _bag_out(bag)


# ---------------------------------------------------------------- consents


@router.get("/me/consents", response_model=ConsentsOut, summary="Her active consents")
async def get_consents(principal: CurrentUser, db: DB) -> ConsentsOut:
    granted = await consent_svc.active_purposes(db, principal.user_id)
    return ConsentsOut(granted=sorted(granted), available=list(consent_svc.PURPOSES))


@router.post("/me/consents", response_model=ConsentsOut, summary="Grant or revoke a consent")
async def set_consent(body: ConsentIn, principal: CurrentUser, db: DB) -> ConsentsOut:
    if body.granted:
        await consent_svc.grant(db, principal.user_id, body.purpose)
    else:
        await consent_svc.revoke(db, principal.user_id, body.purpose)
    return await get_consents(principal, db)


# ---------------------------------------------------------------- dev only

dev_router = APIRouter(tags=["dev"], include_in_schema=False)


@dev_router.get("/dev/outbox")
async def dev_outbox(request: Request) -> list[dict[str, str]]:
    """Dev/test only (never mounted in prod): the console SMS provider's recent messages."""
    provider = request.app.state.sms_provider
    return [{"to": m.to, "text": m.text} for m in getattr(provider, "outbox", [])]

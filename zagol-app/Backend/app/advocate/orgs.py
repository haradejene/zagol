"""Organisations, members, admin MFA and the combined role resolver (SRS 4.12, FR-AUTH-3).

- A super admin creates an organisation with its first manager; managers add or remove members.
- Each member registers an X25519 public key; survivors' clients wrap item keys to these keys.
  A member added later cannot read earlier cases unless her client re-shares (ARCHITECTURE 5).
- Admin MFA: one TOTP secret per admin user (server-sealed), enrolled once, verified per session;
  verification sets `sessions.mfa_verified_at`, which `require_org_role` / `require_super_admin`
  check. A used time step is never accepted twice.
"""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from urllib.parse import quote

import nacl.secret
import nacl.utils
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import totp
from app.auth.rbac import OrgRole, Roles
from app.circle.service import circle_roles
from app.core.errors import ProblemError
from app.core.time import utcnow
from app.db.models import AdminMfa, Organization, OrgMember, Session, Subscription, SuperAdmin

TOTP_ISSUER = "Zagol Admin"


# ---------------------------------------------------------------- roles


async def admin_roles(
    db: AsyncSession, user_id: uuid.UUID
) -> tuple[dict[uuid.UUID, OrgRole], bool]:
    rows = await db.execute(
        select(OrgMember.org_id, OrgMember.role)
        .join(Organization, Organization.id == OrgMember.org_id)
        .where(OrgMember.user_id == user_id, Organization.status == "active")
    )
    org_roles: dict[uuid.UUID, OrgRole] = {r.org_id: r.role for r in rows}
    sa = await db.scalar(select(SuperAdmin.user_id).where(SuperAdmin.user_id == user_id))
    return org_roles, sa is not None


async def combined_roles(db: AsyncSession, user_id: uuid.UUID) -> Roles:
    """`RoleResolver`: trusted-contact roles (S12) plus org roles and super admin (S13).
    Suspended organisations grant nothing."""
    circle = await circle_roles(db, user_id)
    org_roles, super_admin = await admin_roles(db, user_id)
    return Roles(org_roles=org_roles, super_admin=super_admin, trusted_for=circle.trusted_for)


# ---------------------------------------------------------------- organisations and members


async def create_org(
    db: AsyncSession, *, name: str, manager_user_id: uuid.UUID
) -> tuple[Organization, OrgMember]:
    org = Organization(name=name)
    db.add(org)
    await db.flush()
    member = OrgMember(org_id=org.id, user_id=manager_user_id, role="manager")
    db.add(member)
    db.add(Subscription(org_id=org.id, plan="free", status="active", period_start=utcnow()))
    await db.flush()
    return org, member


async def list_orgs(db: AsyncSession) -> Sequence[tuple[Organization, Subscription | None]]:
    rows = await db.execute(
        select(Organization, Subscription)
        .outerjoin(Subscription, Subscription.org_id == Organization.id)
        .order_by(Organization.name)
    )
    return [(o, s) for o, s in rows]


async def set_org_status(db: AsyncSession, org_id: uuid.UUID, status: str) -> Organization:
    org = await db.get(Organization, org_id)
    if org is None:
        raise ProblemError(404, "org_not_found")
    org.status = status
    await db.flush()
    return org


async def active_org(db: AsyncSession, org_id: uuid.UUID) -> Organization:
    org = await db.get(Organization, org_id)
    if org is None or org.status != "active":
        raise ProblemError(404, "org_not_found")
    return org


async def member_of(db: AsyncSession, org_id: uuid.UUID, user_id: uuid.UUID) -> OrgMember:
    m = await db.scalar(
        select(OrgMember).where(OrgMember.org_id == org_id, OrgMember.user_id == user_id)
    )
    if m is None:
        raise ProblemError(403, "org_forbidden")
    return m


async def list_members(db: AsyncSession, org_id: uuid.UUID) -> Sequence[OrgMember]:
    rows = await db.scalars(
        select(OrgMember).where(OrgMember.org_id == org_id).order_by(OrgMember.created_at)
    )
    return list(rows)


async def recipients(db: AsyncSession, org_id: uuid.UUID) -> Sequence[OrgMember]:
    """Members who can receive shared material (a registered public key)."""
    rows = await db.scalars(
        select(OrgMember)
        .where(OrgMember.org_id == org_id, OrgMember.public_key.is_not(None))
        .order_by(OrgMember.id)
    )
    return list(rows)


async def add_member(
    db: AsyncSession, *, org_id: uuid.UUID, user_id: uuid.UUID, role: OrgRole
) -> OrgMember:
    existing = await db.scalar(
        select(OrgMember).where(OrgMember.org_id == org_id, OrgMember.user_id == user_id)
    )
    if existing is not None:
        raise ProblemError(409, "already_member")
    member = OrgMember(org_id=org_id, user_id=user_id, role=role)
    db.add(member)
    await db.flush()
    return member


async def remove_member(db: AsyncSession, *, org_id: uuid.UUID, member_id: uuid.UUID) -> None:
    """Removing a member deletes their wrapped keys (FK cascade): they lose access at once."""
    member = await db.get(OrgMember, member_id)
    if member is None or member.org_id != org_id:
        raise ProblemError(404, "member_not_found")
    if member.role == "manager":
        managers = await db.scalars(
            select(OrgMember.id).where(OrgMember.org_id == org_id, OrgMember.role == "manager")
        )
        if len(list(managers)) <= 1:
            raise ProblemError(409, "last_manager")
    await db.delete(member)
    await db.flush()


async def set_member_key(
    db: AsyncSession, *, org_id: uuid.UUID, user_id: uuid.UUID, public_key: bytes
) -> OrgMember:
    member = await member_of(db, org_id, user_id)
    member.public_key = public_key
    await db.flush()
    return member


# ---------------------------------------------------------------- admin MFA


def _box(secret_key: bytes) -> nacl.secret.SecretBox:
    return nacl.secret.SecretBox(hashlib.sha256(b"admin-mfa:" + secret_key).digest())


@dataclass(frozen=True, slots=True)
class Enrollment:
    secret: str
    otpauth_uri: str


def _is_admin(roles: Roles) -> bool:
    return bool(roles.org_roles) or roles.super_admin


async def enroll_mfa(
    db: AsyncSession, *, user_id: uuid.UUID, roles: Roles, secret_key: bytes
) -> Enrollment:
    """Create (or replace an unconfirmed) TOTP secret. A confirmed one is reset by a super admin."""
    if not _is_admin(roles):
        raise ProblemError(403, "forbidden")
    row = await db.get(AdminMfa, user_id)
    if row is not None and row.confirmed_at is not None:
        raise ProblemError(409, "mfa_already_enrolled")
    secret = totp.new_secret()
    sealed = bytes(_box(secret_key).encrypt(secret.encode(), nacl.utils.random(24)))
    if row is None:
        db.add(AdminMfa(user_id=user_id, totp_secret_ct=sealed))
    else:
        row.totp_secret_ct, row.last_counter = sealed, None
    await db.flush()
    label = quote(f"{TOTP_ISSUER}:{str(user_id)[:8]}")
    uri = f"otpauth://totp/{label}?secret={secret}&issuer={quote(TOTP_ISSUER)}"
    return Enrollment(secret=secret, otpauth_uri=uri)


async def verify_mfa(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    session_id: uuid.UUID,
    roles: Roles,
    code: str,
    secret_key: bytes,
) -> bool:
    """True and marks the session MFA-verified, or False (wrong code or replayed step)."""
    if not _is_admin(roles):
        raise ProblemError(403, "forbidden")
    row = await db.get(AdminMfa, user_id, with_for_update=True)
    if row is None:
        raise ProblemError(409, "mfa_not_enrolled")
    secret = bytes(_box(secret_key).decrypt(row.totp_secret_ct)).decode()
    step = totp.verify(secret, code)
    if step is None or (row.last_counter is not None and step <= row.last_counter):
        return False
    now = utcnow()
    row.last_counter = step
    if row.confirmed_at is None:
        row.confirmed_at = now
    await db.execute(update(Session).where(Session.id == session_id).values(mfa_verified_at=now))
    return True


async def reset_mfa(db: AsyncSession, user_id: uuid.UUID) -> bool:
    row = await db.get(AdminMfa, user_id)
    if row is None:
        return False
    await db.delete(row)
    await db.execute(update(Session).where(Session.user_id == user_id).values(mfa_verified_at=None))
    return True

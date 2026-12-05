"""S3: least-privilege roles and cascade deletion.

- zagol_app cannot UPDATE, DELETE or TRUNCATE audit_logs (append-only).
- zagol_maintenance can delete only audit rows older than the 12-month retention.
- zagol_analytics cannot read core tables.
- Deleting a user removes every row in every table that references users; audit rows stay.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import delete, func, insert, select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

import app.db.models  # noqa: F401
from app.db.base import Base
from app.db.models import (
    AdminMfa,
    Alert,
    AuditLog,
    AuthIdentity,
    Case,
    ChainReceipt,
    Consent,
    EvidenceItem,
    GroupBlocklist,
    InsightEvent,
    KeyBag,
    Organization,
    OrgMember,
    Pack,
    ProtectedHash,
    Session,
    SharedCase,
    SuperAdmin,
    TakedownLog,
    TakeoverItem,
    TelegramGroupConfig,
    TelegramLink,
    TrustedContact,
    User,
    VerificationRecord,
    VerificationVouch,
)
from app.db.session import create_engine

pytestmark = pytest.mark.integration

SYNTHETIC = "synthetic-test-user"  # hard rule 1: fixtures are fictional and labelled


@pytest.fixture
async def owner(db_url: str) -> AsyncIterator[AsyncEngine]:
    engine = create_engine(db_url, role=None)
    yield engine
    await engine.dispose()


@pytest.fixture
async def as_app(db_url: str) -> AsyncIterator[AsyncEngine]:
    engine = create_engine(db_url, role="zagol_app")
    yield engine
    await engine.dispose()


async def _denied(engine: AsyncEngine, stmt: object) -> bool:
    async with engine.connect() as conn:
        try:
            await conn.execute(stmt)  # type: ignore[call-overload]
        except DBAPIError as exc:
            msg = str(exc.orig).lower()
            assert "permission denied" in msg, msg
            return True
        return False


def _audit(at: datetime | None = None) -> dict[str, object]:
    row: dict[str, object] = {
        "id": uuid.uuid4(),
        "actor_kind": "system",
        "action": "test.event",
        "meta": {},
    }
    if at:
        row["at"] = at
    return row


async def test_app_role_is_actually_used(as_app: AsyncEngine) -> None:
    async with as_app.connect() as conn:
        assert (await conn.execute(text("SELECT current_user"))).scalar() == "zagol_app"


async def test_role_survives_errors_and_rollbacks(as_app: AsyncEngine) -> None:
    """Regression: SET ROLE must not be undone when a transaction rolls back."""
    for _ in range(3):
        assert await _denied(as_app, text("TRUNCATE audit_logs"))
        async with as_app.connect() as conn:
            assert (await conn.execute(text("SELECT current_user"))).scalar() == "zagol_app"


async def test_app_can_insert_and_read_audit_but_not_change_it(as_app: AsyncEngine) -> None:
    row = _audit()
    async with as_app.begin() as conn:
        await conn.execute(insert(AuditLog).values(**row))
    async with as_app.connect() as conn:
        assert (await conn.execute(select(AuditLog.id).where(AuditLog.id == row["id"]))).first()

    assert await _denied(as_app, update(AuditLog).values(action="tampered"))
    assert await _denied(as_app, delete(AuditLog).where(AuditLog.id == row["id"]))
    assert await _denied(as_app, text("TRUNCATE audit_logs"))
    async with as_app.connect() as conn:  # still there, unchanged
        got = (await conn.execute(select(AuditLog.action).where(AuditLog.id == row["id"]))).one()
    assert got.action == "test.event"


async def test_maintenance_purges_only_expired_audit_rows(db_url: str, owner: AsyncEngine) -> None:
    old, recent = _audit(datetime.now(UTC) - timedelta(days=400)), _audit()
    async with owner.begin() as conn:
        for row in (old, recent):
            await conn.execute(insert(AuditLog).values(**row))
    maint = create_engine(db_url, role="zagol_maintenance")
    try:
        async with maint.begin() as conn:
            result = await conn.execute(
                delete(AuditLog).where(AuditLog.id.in_([old["id"], recent["id"]]))
            )
            assert result.rowcount == 1  # RLS hides the recent row from DELETE
        assert await _denied(maint, update(AuditLog).values(action="x"))
        assert await _denied(maint, select(User.id))
    finally:
        await maint.dispose()
    async with owner.connect() as conn:
        left = set((await conn.execute(select(AuditLog.id))).scalars())
    assert recent["id"] in left
    assert old["id"] not in left


async def test_analytics_cannot_read_core_tables(db_url: str) -> None:
    analytics = create_engine(db_url, role="zagol_analytics")
    try:
        for model in (User, AuditLog, KeyBag, Session):
            assert await _denied(analytics, select(func.count()).select_from(model))
    finally:
        await analytics.dispose()


async def test_insight_events_are_insert_only_for_app_and_org_isolated_for_analytics(
    db_url: str, as_app: AsyncEngine
) -> None:
    org_a, org_b = uuid.uuid4(), uuid.uuid4()
    async with as_app.begin() as conn:
        await conn.execute(
            insert(Organization),
            [
                {"id": org_a, "name": "Synthetic Org A"},
                {"id": org_b, "name": "Synthetic Org B"},
            ],
        )
        await conn.execute(
            insert(InsightEvent),
            {
                "id": uuid.uuid4(),
                "org_id": org_a,
                "abuse_type": "threat",
                "severity": "high",
                "platform": "telegram",
                "region_coarse": "addis_ababa",
                "week": date(2026, 12, 7),
                "language": "am",
            },
        )
    assert await _denied(as_app, select(InsightEvent.id))

    analytics = create_engine(db_url, role="zagol_analytics")
    try:
        async with analytics.connect() as conn, conn.begin():
            await conn.execute(
                text("SELECT set_config('app.insights_org_id', :org_id, true)"),
                {"org_id": str(org_a)},
            )
            rows_a = (await conn.execute(select(InsightEvent.org_id))).scalars().all()
            assert rows_a == [org_a]
            await conn.execute(
                text("SELECT set_config('app.insights_org_id', :org_id, true)"),
                {"org_id": str(org_b)},
            )
            rows_b = (await conn.execute(select(InsightEvent.org_id))).scalars().all()
            assert rows_b == []
    finally:
        await analytics.dispose()


def _owner_columns() -> dict[str, str]:
    """Tables with a CASCADE foreign key to users -> that owner column."""
    return {
        t.name: fk.parent.name
        for t in Base.metadata.sorted_tables
        for fk in t.foreign_keys
        if fk.column.table.name == "users" and fk.ondelete == "CASCADE"
    }


def _user_owned_tables() -> list[str]:
    return sorted(_owner_columns())


async def test_deleting_user_cascades_to_all_owned_rows(as_app: AsyncEngine) -> None:
    uid = uuid.uuid4()
    now = datetime.now(UTC)
    async with as_app.begin() as conn:
        await conn.execute(insert(User).values(id=uid, pseudonym=SYNTHETIC))
        await conn.execute(
            insert(AuthIdentity).values(
                id=uuid.uuid4(), user_id=uid, kind="code", identifier_hash=b"\x01" * 32,
                secret_hash="$argon2id$synthetic",
            )
        )  # fmt: skip
        await conn.execute(
            insert(Session).values(
                id=uuid.uuid4(), user_id=uid, token_hash=b"\x02" * 32,
                refresh_hash=b"\x07" * 32, access_expires_at=now + timedelta(minutes=15),
                expires_at=now + timedelta(days=30),
            )
        )  # fmt: skip
        await conn.execute(
            insert(Consent).values(id=uuid.uuid4(), user_id=uid, purpose="deep_check",
                                   state="granted")
        )  # fmt: skip
        await conn.execute(
            insert(KeyBag).values(
                user_id=uid, public_key=b"\x03" * 32, wrapped_private_key=b"\x04" * 72,
                kdf_params={"alg": "argon2id", "synthetic": True},
                alt_public_key=b"\x05" * 32, alt_wrapped_private_key=b"\x06" * 72,
                alt_kdf_params={"alg": "argon2id", "synthetic": True},
            )
        )  # fmt: skip
        await conn.execute(
            insert(AuditLog).values(**{**_audit(), "actor_kind": "user", "actor_id": uid})
        )
        cid = uuid.uuid4()
        await conn.execute(
            insert(Case).values(
                id=cid,
                user_id=uid,
                title_ct=b"\x08" * 48,
                genesis_hash="a" * 64,
                last_chain_hash="b" * 64,
                next_seq=2,
            )
        )
        eid = uuid.uuid4()
        await conn.execute(
            insert(EvidenceItem).values(
                id=eid,
                case_id=cid,
                user_id=uid,
                seq=1,
                ciphertext_ref=f"u/{uid}/cases/{cid}/synthetic.bin",
                wrapped_item_key=b"\x09" * 80,
                captured_at=now,
                category="threat",
                severity="high",
                reason_codes=["VIOLENCE_THREAT"],
                item_hash="c" * 64,
                prev_chain_hash="a" * 64,
                chain_hash="b" * 64,
                size_bytes=64,
                mime="text/plain",
            )
        )
        await conn.execute(
            insert(ChainReceipt).values(
                id=uuid.uuid4(),
                case_id=cid,
                user_id=uid,
                seq=1,
                chain_hash="b" * 64,
                received_at=now,
                signature=b"\x0a" * 64,
                key_id="0" * 16,
            )
        )

        # S10-S12 tables (synthetic values only).
        await conn.execute(
            insert(TelegramLink).values(
                id=uuid.uuid4(), user_id=uid, telegram_user_id_hash=b"\x0b" * 32,
                chat_id_ct=b"\x0c" * 40,
            )
        )  # fmt: skip
        await conn.execute(
            insert(TelegramGroupConfig).values(
                id=uuid.uuid4(), telegram_chat_id_hash=b"\x0d" * 32, owner_user_id=uid
            )
        )
        await conn.execute(
            insert(ProtectedHash).values(id=uuid.uuid4(), user_id=uid, hash=b"\x0e" * 8)
        )
        await conn.execute(
            insert(GroupBlocklist).values(
                id=uuid.uuid4(), telegram_chat_id_hash=b"\x0f" * 32, created_by=uid
            )
        )
        await conn.execute(
            insert(TakedownLog).values(
                id=uuid.uuid4(), user_id=uid, platform="telegram", followup_at=now
            )
        )
        contact_id = uuid.uuid4()
        await conn.execute(
            insert(TrustedContact).values(
                id=contact_id, user_id=uid, channel="phone", state="accepted",
                contact_hash=b"\x10" * 32, contact_ct=b"\x11" * 40,
            )
        )  # fmt: skip
        await conn.execute(
            insert(TakeoverItem).values(
                id=uuid.uuid4(), contact_id=contact_id, user_id=uid, item_id=eid,
                wrapped_item_key=b"\x12" * 80,
            )
        )  # fmt: skip
        await conn.execute(insert(Alert).values(id=uuid.uuid4(), user_id=uid, kind="help"))

        # S13 tables (synthetic values only).
        org_id = uuid.uuid4()
        await conn.execute(insert(Organization).values(id=org_id, name="Synthetic Org"))
        await conn.execute(
            insert(OrgMember).values(id=uuid.uuid4(), org_id=org_id, user_id=uid, role="manager")
        )
        await conn.execute(insert(AdminMfa).values(user_id=uid, totp_secret_ct=b"\x13" * 40))
        await conn.execute(insert(SuperAdmin).values(user_id=uid))
        await conn.execute(
            insert(SharedCase).values(
                id=uuid.uuid4(), user_id=uid, case_id=cid, org_id=org_id, share_mode="anonymous",
                case_code="ZG-SYNT-0001", owner_ref=b"\x14" * 32, thread_public_key=b"\x15" * 32,
                thread_key_wrapped=b"\x16" * 80,
            )
        )  # fmt: skip
        await conn.execute(
            insert(Pack).values(
                id=uuid.uuid4(), code="0000-0000-0000-0000-0", case_id=cid, user_id=uid,
                manifest_json={"synthetic": True}, manifest_sig=b"\x17" * 64, key_id="0" * 16,
            )
        )  # fmt: skip

        # S19 tables (synthetic values only).
        vrec_id = uuid.uuid4()
        await conn.execute(
            insert(VerificationRecord).values(
                id=vrec_id, user_id=uid, route="vouch", status="pending"
            )
        )
        await conn.execute(
            insert(VerificationVouch).values(
                id=uuid.uuid4(), verification_id=vrec_id, subject_user_id=uid, voucher_user_id=None
            )
        )

    owners = _owner_columns()
    tables = _user_owned_tables()
    assert tables == [
        "admin_mfa",
        "alerts",
        "auth_identities",
        "cases",
        "chain_receipts",
        "consents",
        "evidence_items",
        "group_blocklists",
        "key_bags",
        "org_members",
        "packs",
        "protected_hashes",
        "sessions",
        "shared_cases",
        "super_admins",
        "takedown_logs",
        "takeover_items",
        "telegram_group_configs",
        "telegram_links",
        "trusted_contacts",
        "verification_records",
        "verification_vouches",
    ]

    async def counts() -> dict[str, int]:
        out: dict[str, int] = {}
        async with as_app.connect() as conn:
            for t in tables:
                table = Base.metadata.tables[t]
                q = select(func.count()).select_from(table).where(table.c[owners[t]] == uid)
                out[t] = int((await conn.execute(q)).scalar_one())
        return out

    before = await counts()
    # Every user-owned table must be populated, so a new table without fixture data fails here.
    assert all(n > 0 for n in before.values()), before

    async with as_app.begin() as conn:
        await conn.execute(delete(User).where(User.id == uid))

    assert all(n == 0 for n in (await counts()).values())
    async with as_app.connect() as conn:  # audit trail survives deletion (plan 000 C3)
        kept = await conn.execute(select(AuditLog.id).where(AuditLog.actor_id == uid))
        assert kept.first() is not None


async def test_constraints_reject_bad_rows(as_app: AsyncEngine) -> None:
    for bad in (
        insert(User).values(id=uuid.uuid4(), pseudonym=SYNTHETIC, tier=3),
        insert(User).values(id=uuid.uuid4(), pseudonym=SYNTHETIC, language="fr"),
        insert(AuditLog).values(**{**_audit(), "action": "Bad Action!"}),
    ):
        async with as_app.connect() as conn:
            with pytest.raises(DBAPIError, match="check constraint"):
                await conn.execute(bad)

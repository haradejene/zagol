"""Seed deterministic, fictional demo data (`make seed`). Never run in production."""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import secrets
import sys
import uuid
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from nacl import pwhash, secret
from nacl.encoding import RawEncoder
from nacl.public import PrivateKey
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.assistant.embed import build_embedder
from app.auth.service import hash_secret, normalize_account_code
from app.auth.tokens import identifier_hash, pepper_bytes
from app.core.settings import Settings, get_settings
from app.db.models import (
    AuthIdentity,
    Case,
    InsightEvent,
    KeyBag,
    Organization,
    OrgMember,
    Subscription,
    User,
)
from app.db.models.insights import ABUSE_TYPES, LANGUAGES, PLATFORMS, REGIONS, SEVERITIES
from app.db.session import create_engine, make_sessionmaker
from app.insights.service import current_week
from app.vault.chain import genesis_hash
from app.vault.crypto import aead_encrypt, generate_item_key, seal_to_public_key
from scripts.generate_synthetic import generate
from scripts.ingest_kb import ingest

ROOT = Path(__file__).resolve().parents[1]
DEMO_ORG_ID = uuid.uuid5(uuid.NAMESPACE_URL, "zagol:synthetic-demo:org:v1")
SURVIVOR_ID = uuid.uuid5(uuid.NAMESPACE_URL, "zagol:synthetic-demo:survivor:v1")
MANAGER_ID = uuid.uuid5(uuid.NAMESPACE_URL, "zagol:synthetic-demo:manager:v1")
ADVOCATE_ID = uuid.uuid5(uuid.NAMESPACE_URL, "zagol:synthetic-demo:advocate:v1")
ACCOUNT_CODE = "SYNT-0000-0000-0001"
MANAGER_ACCOUNT_CODE = "SYNT-0000-0000-0002"
ADVOCATE_ACCOUNT_CODE = "SYNT-0000-0000-0003"
ACCOUNT_SECRET = (
    base64.urlsafe_b64encode(b"zagol-demo-account-secret-v1!!" + b"\x00" * 2)
    .decode("ascii")
    .rstrip("=")
)
PIN = "246810"
DECOY_PIN = "135790"
SAMPLE_CASE_ID = uuid.uuid5(uuid.NAMESPACE_URL, "zagol:synthetic-demo:case:v2")
SAMPLE_CASE_TITLE = "SYNTHETIC DEMO: sample harassment report"


def b64u(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def _keybag_slot(pin: str) -> tuple[bytes, bytes, dict[str, Any]]:
    private_key = secrets.token_bytes(32)
    private = PrivateKey(private_key)
    public_key = bytes(private.public_key)
    salt = secrets.token_bytes(pwhash.argon2id.SALTBYTES)
    opslimit = pwhash.argon2id.OPSLIMIT_MIN
    memlimit = pwhash.argon2id.MEMLIMIT_MIN
    kek = pwhash.argon2id.kdf(
        secret.SecretBox.KEY_SIZE,
        pin.encode("utf-8"),
        salt,
        opslimit=opslimit,
        memlimit=memlimit,
        encoder=RawEncoder,
    )
    wrapped = bytes(secret.SecretBox(kek).encrypt(private_key))
    return (
        public_key,
        wrapped,
        {
            "alg": "argon2id13",
            "opslimit": opslimit,
            "memlimit": memlimit,
            "salt": b64u(salt),
        },
    )


async def _ensure_user(
    session: AsyncSession,
    settings: Settings,
    *,
    user_id: uuid.UUID,
    pseudonym: str,
    language: str,
    account_code: str,
    account_secret: bytes,
) -> None:
    user = await session.get(User, user_id)
    if user is None:
        user = User(id=user_id, pseudonym=pseudonym, tier=1, language=language)
        session.add(user)
    else:
        user.pseudonym = pseudonym
        user.tier = 1
        user.language = language
        user.status = "active"

    normalized_code = normalize_account_code(account_code)
    code_hash = identifier_hash(pepper_bytes(settings), "code", normalized_code)
    identity = await session.scalar(
        select(AuthIdentity).where(
            AuthIdentity.kind == "code", AuthIdentity.identifier_hash == code_hash
        )
    )
    if identity is None:
        identity = AuthIdentity(
            user_id=user_id,
            kind="code",
            identifier_hash=code_hash,
            secret_hash=await hash_secret(account_secret, settings.argon2_profile),
        )
        session.add(identity)
    else:
        identity.user_id = user_id
        identity.secret_hash = await hash_secret(account_secret, settings.argon2_profile)


async def _seed_keybag(session: AsyncSession, user_id: uuid.UUID) -> tuple[bytes, bytes]:
    bag = await session.get(KeyBag, user_id)
    if bag is None:
        primary_pk, primary_wrapped, primary_kdf = _keybag_slot(PIN)
        alternate_pk, alternate_wrapped, alternate_kdf = _keybag_slot(DECOY_PIN)
        bag = KeyBag(
            user_id=user_id,
            public_key=primary_pk,
            wrapped_private_key=primary_wrapped,
            kdf_params=primary_kdf,
            alt_public_key=alternate_pk,
            alt_wrapped_private_key=alternate_wrapped,
            alt_kdf_params=alternate_kdf,
        )
        session.add(bag)
    else:
        primary_pk = bag.public_key

    item_key = generate_item_key()
    wrapped_item_key = seal_to_public_key(item_key, primary_pk)
    encrypted_title = aead_encrypt(
        SAMPLE_CASE_TITLE.encode("utf-8"),
        aad=user_id.bytes + b"case-title",
        key=item_key,
    )
    title_ct = len(wrapped_item_key).to_bytes(2, "big") + wrapped_item_key + encrypted_title
    return primary_pk, title_ct


async def _ensure_member(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    role: str,
    private_seed: bytes,
) -> None:
    member = await session.scalar(
        select(OrgMember).where(
            OrgMember.org_id == DEMO_ORG_ID,
            OrgMember.user_id == user_id,
        )
    )
    public_key = bytes(PrivateKey(private_seed).public_key)
    if member is None:
        session.add(
            OrgMember(
                org_id=DEMO_ORG_ID,
                user_id=user_id,
                role=role,
                public_key=public_key,
            )
        )
    else:
        member.role = role
        member.public_key = public_key


async def seed(session: AsyncSession, settings: Settings) -> dict[str, int]:
    """Create stable fictional accounts, organization, encrypted case, and synthetic events."""
    if settings.app_env == "prod":
        raise RuntimeError("seed refuses to run in prod")

    secret_bytes = base64.urlsafe_b64decode(ACCOUNT_SECRET + "=" * (-len(ACCOUNT_SECRET) % 4))
    await _ensure_user(
        session,
        settings,
        user_id=SURVIVOR_ID,
        pseudonym="Synthetic Demo Survivor",
        language="am",
        account_code=ACCOUNT_CODE,
        account_secret=secret_bytes,
    )
    await _ensure_user(
        session,
        settings,
        user_id=MANAGER_ID,
        pseudonym="Synthetic Demo Manager",
        language="en",
        account_code=MANAGER_ACCOUNT_CODE,
        account_secret=hash_secret_value("manager"),
    )
    await _ensure_user(
        session,
        settings,
        user_id=ADVOCATE_ID,
        pseudonym="Synthetic Demo Advocate",
        language="am",
        account_code=ADVOCATE_ACCOUNT_CODE,
        account_secret=hash_secret_value("advocate"),
    )

    organization = await session.get(Organization, DEMO_ORG_ID)
    if organization is None:
        session.add(
            Organization(id=DEMO_ORG_ID, name="Synthetic Demo Organization", status="active")
        )
    else:
        organization.name = "Synthetic Demo Organization"
        organization.status = "active"

    await session.flush()
    await _ensure_member(
        session,
        user_id=MANAGER_ID,
        role="manager",
        private_seed=b"zagol-synthetic-demo-manager-key-v1"[:32].ljust(32, b"\x00"),
    )
    await _ensure_member(
        session,
        user_id=ADVOCATE_ID,
        role="advocate",
        private_seed=b"zagol-synthetic-demo-advocate-key-v1"[:32].ljust(32, b"\x00"),
    )

    subscription = await session.scalar(
        select(Subscription).where(Subscription.org_id == DEMO_ORG_ID)
    )
    if subscription is None:
        session.add(
            Subscription(
                org_id=DEMO_ORG_ID,
                plan="enterprise",
                status="active",
                period_start=datetime.now(UTC),
            )
        )
    else:
        subscription.plan = "enterprise"
        subscription.status = "active"

    primary_public_key, title_ct = await _seed_keybag(session, SURVIVOR_ID)
    sample_genesis_hash = genesis_hash(SAMPLE_CASE_ID)
    case = await session.get(Case, SAMPLE_CASE_ID)
    if case is None:
        session.add(
            Case(
                id=SAMPLE_CASE_ID,
                user_id=SURVIVOR_ID,
                title_ct=title_ct,
                genesis_hash=sample_genesis_hash,
                last_chain_hash=sample_genesis_hash,
                insight_opt_in=True,
                insight_contributed=False,
            )
        )
    else:
        case.user_id = SURVIVOR_ID
        case.title_ct = title_ct
        case.status = "open"
        case.share_mode = "none"
        case.insight_opt_in = True
        case.insight_contributed = False

    current_events = await session.scalar(
        select(func.count())
        .select_from(InsightEvent)
        .where(InsightEvent.org_id == DEMO_ORG_ID, InsightEvent.synthetic.is_(True))
    )
    events_added = 0
    if not current_events:
        session.add_all(
            [
                InsightEvent(
                    org_id=DEMO_ORG_ID,
                    abuse_type=ABUSE_TYPES[index % len(ABUSE_TYPES)],
                    severity=SEVERITIES[index % len(SEVERITIES)],
                    platform=PLATFORMS[index % len(PLATFORMS)],
                    region_coarse=REGIONS[index % len(REGIONS)],
                    week=current_week(),
                    language=LANGUAGES[index % len(LANGUAGES)],
                    synthetic=True,
                )
                for index in range(120)
            ]
        )
        events_added = 120

    await session.flush()
    return {
        "synthetic_users": 3,
        "organizations": 1,
        "advocate_accounts": 2,
        "encrypted_cases": 1,
        "synthetic_insight_events_added": events_added,
        "vault_public_key_bytes": len(primary_public_key),
    }


def hash_secret_value(label: str) -> bytes:
    return (f"zagol-synthetic-demo-{label}-secret-v1".encode("ascii") + b"\x00" * 64)[:32]


def seed_benchmark_subset() -> int:
    """Write a small, explicitly synthetic test-split benchmark for local demos."""
    rows, _ = generate(seed=7, samples=2)
    subset = [asdict(row) for row in rows if row.split == "test"][:16]
    if not subset:
        raise RuntimeError("synthetic generator produced no test-split benchmark rows")
    destination = ROOT / "data" / "benchmark" / "demo-synthetic.jsonl"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in subset),
        encoding="utf-8",
    )
    return len(subset)


async def prepare_assets(settings: Settings, *, embedder_name: str | None = None) -> dict[str, int]:
    if settings.app_env == "prod":
        raise RuntimeError("seed assets refuse to run in prod")
    benchmark_rows = seed_benchmark_subset()
    selected_embedder = embedder_name if embedder_name is not None else settings.embeddings_model
    embedder = build_embedder(selected_embedder)
    kb_stats = await ingest(
        settings.database_url,
        embedder,
        role=settings.db_role or None,
    )
    return {
        "synthetic_benchmark_rows": benchmark_rows,
        "kb_documents": kb_stats["documents"],
        "kb_chunks": kb_stats["chunks"],
    }


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skip-assets", action="store_true", help="skip KB and benchmark setup")
    args = parser.parse_args()
    settings = get_settings()
    if settings.app_env == "prod":
        print("seed: refusing to run in prod", file=sys.stderr)
        return 1
    engine = create_engine(settings.database_url, role=settings.db_role or None)
    try:
        async with make_sessionmaker(engine)() as session:
            counts = await seed(session, settings)
            await session.commit()
        if not args.skip_assets:
            counts.update(await prepare_assets(settings))
    finally:
        await engine.dispose()
    print("seed: fictional synthetic data ready")
    for name, count in counts.items():
        print(f"  {name}={count}")
    print(f"  demo_account_code={ACCOUNT_CODE}")
    print(f"  demo_account_secret={ACCOUNT_SECRET}")
    print("  demo_pin=246810")
    print(f"  demo_manager_code={MANAGER_ACCOUNT_CODE}")
    print(f"  demo_manager_secret={b64u(hash_secret_value('manager'))}")
    print(f"  demo_advocate_code={ADVOCATE_ACCOUNT_CODE}")
    print(f"  demo_advocate_secret={b64u(hash_secret_value('advocate'))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))

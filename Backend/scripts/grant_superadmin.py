"""Grant or revoke platform super admin (FR-PAY-4). Operator-only; run inside the api container.

    python -m scripts.grant_superadmin <user_id> [--revoke] [--database-url URL]

Writes an audit row (actor `system`). The super admin must still enrol TOTP
(`POST /api/v1/admin/mfa/enroll`) before any super admin route works.
"""

from __future__ import annotations

import argparse
import asyncio
import uuid

from sqlalchemy import delete, select

from app.advocate.audit import audit
from app.core.settings import get_settings
from app.db.models import SuperAdmin, User
from app.db.session import create_engine, make_sessionmaker


async def grant(database_url: str, user_id: uuid.UUID, *, revoke: bool, role: str | None) -> str:
    engine = create_engine(database_url, role=role)
    try:
        async with make_sessionmaker(engine)() as s, s.begin():
            if await s.get(User, user_id) is None:
                return "user_not_found"
            exists = await s.scalar(select(SuperAdmin.user_id).where(SuperAdmin.user_id == user_id))
            if revoke:
                if exists is None:
                    return "not_super_admin"
                await s.execute(delete(SuperAdmin).where(SuperAdmin.user_id == user_id))
            elif exists is None:
                s.add(SuperAdmin(user_id=user_id))
            else:
                return "already_super_admin"
            action = "superadmin.revoked" if revoke else "superadmin.granted"
            await audit(
                s, actor_kind="system", actor_id=None, action=action, target_kind="user",
                target_id=user_id,
            )  # fmt: skip
        return "revoked" if revoke else "granted"
    finally:
        await engine.dispose()


def main() -> None:
    cfg = get_settings()
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("user_id", type=uuid.UUID)
    ap.add_argument("--revoke", action="store_true")
    ap.add_argument("--database-url", default=cfg.database_url)
    args = ap.parse_args()
    print(asyncio.run(grant(args.database_url, args.user_id, revoke=args.revoke,
                            role=cfg.db_role or None)))  # fmt: skip


if __name__ == "__main__":
    main()

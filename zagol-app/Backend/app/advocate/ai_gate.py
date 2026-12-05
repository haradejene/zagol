"""`ai_gate`: route dependency for admin AI endpoints (FR-AIA-6).

Order of checks: signed-in org member (403 `org_forbidden`), fresh admin MFA (403 `mfa_required`),
then the org's subscription: no active paid plan -> 402 `subscription_required`; an active plan
without AI (Insights) -> 403 `plan_feature_unavailable`. Basic case handling is never gated.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import Depends

from app.advocate.subscriptions import get_subscription, require_feature, state_of
from app.auth.deps import DB
from app.auth.rbac import Principal, require_org_role


async def ai_gate(
    org_id: uuid.UUID,
    principal: Annotated[Principal, Depends(require_org_role())],
    db: DB,
) -> Principal:
    require_feature(state_of(await get_subscription(db, org_id)), "ai")
    return principal


AIGated = Annotated[Principal, Depends(ai_gate)]

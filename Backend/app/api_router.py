"""Versioned API router (`/api/v1`). Each module's router is included here as its slice lands."""

from __future__ import annotations

from fastapi import APIRouter

from app.advocate.admin_router import router as admin_router
from app.advocate.router import plans_router
from app.advocate.router import router as share_router
from app.advocate.superadmin_router import router as superadmin_router
from app.ai.assistant.router import router as assistant_router
from app.ai.router import router as ai_router
from app.ai.safety_router import router as ai_safety_router
from app.auth.router import router as auth_router
from app.channels.router import router as channels_router
from app.circle.router import router as circle_router
from app.community.router import router as community_router
from app.insights.router import router as insights_router
from app.photo.router import router as photo_router
from app.stalking.router import router as stalking_router
from app.telegram.router import router as telegram_router
from app.vault.packs_router import router as packs_router
from app.vault.router import router as vault_router
from app.verification.admin_router import router as verification_admin_router
from app.verification.router import router as verification_router

API_PREFIX = "/api/v1"

api_router = APIRouter(prefix=API_PREFIX)
api_router.include_router(auth_router)
api_router.include_router(ai_router)
api_router.include_router(vault_router)
api_router.include_router(packs_router)
api_router.include_router(ai_safety_router)
api_router.include_router(telegram_router)
api_router.include_router(photo_router)
api_router.include_router(stalking_router)
api_router.include_router(assistant_router)
api_router.include_router(circle_router)
api_router.include_router(community_router)
api_router.include_router(share_router)
api_router.include_router(admin_router)
api_router.include_router(superadmin_router)
api_router.include_router(plans_router)
api_router.include_router(verification_router)
api_router.include_router(verification_admin_router)
api_router.include_router(channels_router)
api_router.include_router(insights_router)

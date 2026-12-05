"""USSD, fixed-keyword SMS and template-backed low-bandwidth content endpoints."""

from __future__ import annotations

import hashlib
import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import PlainTextResponse

from app.auth.deps import RedisDep, SettingsDep
from app.channels import content, sms
from app.channels.schemas import (
    GuidanceTopicOut,
    SmsIn,
    SmsOut,
    UssdCallbackIn,
    UssdSimulatorIn,
    UssdSimulatorOut,
)
from app.channels.ussd import UssdCatalog, handle_ussd
from app.core.i18n import Lang
from app.core.ratelimit import rate_limit

router = APIRouter(tags=["channels"])
SimulatorTopic = Literal["safety_guide", "what_to_do_now", "nearest_services", "helplines"]


def _catalog(request: Request) -> UssdCatalog:
    catalog: UssdCatalog = request.app.state.ussd_catalog
    return catalog


CatalogDep = Annotated[UssdCatalog, Depends(_catalog)]


@router.post(
    "/channels/ussd",
    response_class=PlainTextResponse,
    dependencies=[Depends(rate_limit("ussd", limit=60, window_s=60))],
    summary="USSD aggregator callback (CON/END plain-text response)",
)
async def ussd_callback(
    body: UssdCallbackIn,
    redis: RedisDep,
    settings: SettingsDep,
    catalog: CatalogDep,
) -> PlainTextResponse:
    result = await handle_ussd(
        redis,
        catalog,
        settings,
        session_id=body.session_id,
        phone_hash=body.phone_hash,
        text_path=body.text,
    )
    return PlainTextResponse(result.response)


@router.post(
    "/channels/ussd/simulator",
    response_model=UssdSimulatorOut,
    dependencies=[Depends(rate_limit("ussd_simulator", limit=120, window_s=60))],
    summary="Synthetic USSD simulator endpoint (Amharic by default)",
)
async def simulate_ussd(
    body: UssdSimulatorIn,
    redis: RedisDep,
    settings: SettingsDep,
    catalog: CatalogDep,
) -> UssdSimulatorOut:
    session_id = body.session_id or uuid.uuid4()
    phone_hash = hashlib.sha256(b"synthetic-ussd-simulator").hexdigest()
    result = await handle_ussd(
        redis,
        catalog,
        settings,
        session_id=str(session_id),
        phone_hash=phone_hash,
        text_path=body.text,
        initial_language=body.language,
    )
    return UssdSimulatorOut(
        sessionId=session_id,
        response=result.response,
        language=result.language,
        needs_native_review=result.needs_native_review,
        audio_id=result.audio_id,
    )


@router.post(
    "/channels/sms",
    response_model=SmsOut,
    dependencies=[Depends(rate_limit("sms_guidance", limit=15, window_s=60))],
    summary="Return guidance for a fixed SMS keyword; never accepts abuse content",
)
async def sms_keyword(
    body: SmsIn,
    catalog: CatalogDep,
) -> SmsOut:
    return sms.answer_keyword(catalog, body)


@router.get(
    "/content/guidance",
    response_model=GuidanceTopicOut,
    summary="Localized human-written guidance and its recorded-audio identifier",
)
async def get_guidance(
    catalog: CatalogDep,
    language: Annotated[Lang, Query(alias="lang")] = "en",
    topic: SimulatorTopic = "safety_guide",
    region: str | None = Query(default=None, max_length=32),
) -> GuidanceTopicOut:
    return content.guidance(catalog, language=language, topic=topic, region=region)

"""Localized guidance and the reviewed referral directory."""

from __future__ import annotations

from app.advocate.catalogue import referral_directory
from app.channels.schemas import GuidanceServiceOut, GuidanceTopicOut
from app.channels.ussd import GUIDANCE_TOPICS, REGIONS, UssdCatalog
from app.core.errors import ProblemError
from app.core.i18n import Lang


def guidance(
    catalog: UssdCatalog,
    *,
    language: Lang,
    topic: str,
    region: str | None = None,
) -> GuidanceTopicOut:
    if topic not in GUIDANCE_TOPICS:
        raise ProblemError(404, "guidance_not_found")
    if region is not None and region not in REGIONS:
        raise ProblemError(422, "invalid_region")

    template = catalog.get(language)
    entry = template.guidance[topic]
    services: list[GuidanceServiceOut] = []
    if topic in ("nearest_services", "helplines"):
        services = [
            GuidanceServiceOut(
                name=item.name,
                kind=item.kind,
                region=item.region,
                contact=item.contact,
                verified=item.verified,
            )
            for item in referral_directory().values()
            if (
                (topic == "helplines" and item.region == "national")
                or (
                    topic == "nearest_services"
                    and region is not None
                    and item.region in ("national", region)
                )
            )
            and (topic != "helplines" or item.kind in ("helpline", "police", "legal_aid"))
        ]
    text = entry.text
    if topic in ("nearest_services", "helplines"):
        if any(not item.verified for item in services):
            text = f"{text} {template.directory_unverified}"
        if services:
            text = f"{text} " + " ".join(f"{item.name}: {item.contact}." for item in services)
        if (
            topic == "nearest_services"
            and region
            and not any(
                item.region == region and item.verified for item in referral_directory().values()
            )
        ):
            text = f"{text} {template.no_regional_services}"

    return GuidanceTopicOut(
        topic=topic,
        language=language,
        text=text,
        audio_id=entry.audio_id,
        needs_native_review=template.needs_native_review or entry.needs_native_review,
        services=services,
    )

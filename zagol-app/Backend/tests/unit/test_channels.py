from __future__ import annotations

import hashlib
import time

import pytest
from pydantic import ValidationError

from app.advocate.catalogue import ReferralService
from app.channels.content import guidance
from app.channels.schemas import SmsIn, UssdCallbackIn
from app.channels.sms import answer_keyword
from app.channels.ussd import UssdCatalog, handle_ussd
from app.core.settings import Settings


class MemoryRedis:
    def __init__(self) -> None:
        self.values: dict[str, str] = {}
        self.expires: dict[str, float] = {}
        self.clock = time.monotonic

    async def get(self, key: str) -> str | None:
        if self.expires.get(key, 0) <= self.clock():
            self.values.pop(key, None)
            self.expires.pop(key, None)
            return None
        return self.values.get(key)

    async def set(self, key: str, value: str, *, ex: int) -> bool:
        self.values[key] = value
        self.expires[key] = self.clock() + ex
        return True

    async def delete(self, key: str) -> int:
        existed = key in self.values
        self.values.pop(key, None)
        self.expires.pop(key, None)
        return int(existed)

    def dump(self) -> str:
        return repr(self.values)


@pytest.fixture
def catalog() -> UssdCatalog:
    return UssdCatalog()


@pytest.fixture
def settings() -> Settings:
    return Settings(app_env="test", ussd_session_ttl_s=120)


@pytest.mark.asyncio
@pytest.mark.parametrize("language", ["en", "am", "om", "ti"])
async def test_menu_navigation_and_language_switch(language: str, catalog, settings) -> None:
    redis = MemoryRedis()
    session_id = f"session-{language}"
    phone_hash = hashlib.sha256(f"phone-{language}".encode()).hexdigest()

    main = await handle_ussd(
        redis,
        catalog,
        settings,
        session_id=session_id,
        phone_hash=phone_hash,
        text_path="",
        initial_language=language,
    )
    assert main.response.startswith(f"CON {catalog.get(language).nodes['main'].prompt}")
    assert main.needs_native_review is (language != "en")

    safety = await handle_ussd(
        redis,
        catalog,
        settings,
        session_id=session_id,
        phone_hash=phone_hash,
        text_path="1",
        initial_language="en",
    )
    assert safety.audio_id == catalog.get(language).guidance["safety_guide"].audio_id
    assert "0." in safety.response

    services = await handle_ussd(
        redis,
        catalog,
        settings,
        session_id=session_id,
        phone_hash=phone_hash,
        text_path="3*1",
        initial_language="en",
    )
    assert catalog.get(language).no_regional_services in services.response

    back = await handle_ussd(
        redis,
        catalog,
        settings,
        session_id=session_id,
        phone_hash=phone_hash,
        text_path="3*1*0",
        initial_language="en",
    )
    assert back.response.startswith(f"CON {catalog.get(language).nodes['main'].prompt}")

    switched = await handle_ussd(
        redis,
        catalog,
        settings,
        session_id=f"switch-{language}",
        phone_hash=phone_hash,
        text_path="5*2",
        initial_language="en",
    )
    assert switched.language == "am"
    assert switched.needs_native_review


@pytest.mark.asyncio
async def test_language_state_expires_and_redis_holds_no_identifiers_or_content(
    catalog: UssdCatalog, settings: Settings
) -> None:
    redis = MemoryRedis()
    now = [100.0]
    redis.clock = lambda: now[0]
    raw_phone = "+251900000000"
    phone_hash = hashlib.sha256(raw_phone.encode()).hexdigest()
    session_id = "canary-session-id"

    await handle_ussd(
        redis,
        catalog,
        settings,
        session_id=session_id,
        phone_hash=phone_hash,
        text_path="5*2",
        initial_language="en",
    )
    snapshot = redis.dump()
    assert raw_phone not in snapshot
    assert phone_hash not in snapshot
    assert session_id not in snapshot
    assert "5*2" not in snapshot
    assert all(value == '{"language":"am"}' for value in redis.values.values())

    now[0] += settings.ussd_session_ttl_s + 1
    reset = await handle_ussd(
        redis,
        catalog,
        settings,
        session_id=session_id,
        phone_hash=phone_hash,
        text_path="",
        initial_language="en",
    )
    assert reset.language == "en"


def test_sms_only_accepts_fixed_keywords_and_includes_guidance(catalog: UssdCatalog) -> None:
    phone_hash = hashlib.sha256(b"synthetic phone").hexdigest()
    response = answer_keyword(
        catalog, SmsIn.model_validate({"phoneHash": phone_hash, "text": " helpline "})
    )
    assert response.guidance_only
    assert "7711" in response.text

    help_response = answer_keyword(
        catalog, SmsIn.model_validate({"phoneHash": phone_hash, "text": "HELP"})
    )
    assert catalog.get("en").guidance["safety_guide"].text in help_response.text

    amharic_response = answer_keyword(
        catalog, SmsIn.model_validate({"phoneHash": phone_hash, "text": "AM"})
    )
    assert amharic_response.language == "am"
    assert amharic_response.needs_native_review

    with pytest.raises(ValidationError):
        SmsIn.model_validate({"phoneHash": phone_hash, "text": "Someone is threatening me"})

    with pytest.raises(ValidationError):
        UssdCallbackIn.model_validate(
            {"sessionId": "session", "phoneHash": "+251900000000", "text": "1"}
        )


def test_nearest_services_are_scoped_to_the_selected_region(catalog, monkeypatch) -> None:
    national = ReferralService(
        id="national-help",
        name="National help",
        kind="helpline",
        region="national",
        contact="7711",
        languages=("en",),
        verified=False,
        source="test fixture",
    )
    afar = ReferralService(
        id="afar-help",
        name="Afar help",
        kind="shelter",
        region="afar",
        contact="000",
        languages=("en",),
        verified=True,
        source="test fixture",
    )
    oromia = ReferralService(
        id="oromia-help",
        name="Oromia help",
        kind="shelter",
        region="oromia",
        contact="111",
        languages=("en",),
        verified=True,
        source="test fixture",
    )
    monkeypatch.setattr(
        "app.channels.content.referral_directory",
        lambda: {service.id: service for service in (national, afar, oromia)},
    )

    response = guidance(catalog, language="en", topic="nearest_services", region="afar")
    assert {service.region for service in response.services} == {"national", "afar"}
    assert "Oromia help" not in response.text
    assert "7711" in response.text
    assert "000" in response.text


def test_guidance_returns_audio_identifier_and_native_review_flag(catalog: UssdCatalog) -> None:
    response = guidance(catalog, language="am", topic="safety_guide")
    assert response.audio_id == "ussd_am_safety_guide"
    assert not response.audio_available
    assert response.needs_native_review


@pytest.mark.asyncio
async def test_exit_returns_end_and_clears_session(
    catalog: UssdCatalog, settings: Settings
) -> None:
    redis = MemoryRedis()
    phone_hash = hashlib.sha256(b"synthetic phone").hexdigest()
    result = await handle_ussd(
        redis,
        catalog,
        settings,
        session_id="exit-session",
        phone_hash=phone_hash,
        text_path="0",
    )
    assert result.response.startswith("END ")
    assert not redis.values

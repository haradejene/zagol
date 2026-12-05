"""USSD menu loading and stateless menu-path handling with short-lived Redis language state."""

from __future__ import annotations

import hashlib
import hmac
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.advocate.catalogue import referral_directory
from app.auth.tokens import pepper_bytes
from app.channels.schemas import GuidanceServiceOut
from app.core.errors import ProblemError
from app.core.i18n import SUPPORTED, Lang
from app.core.settings import Settings

USSD_DIR = Path(__file__).resolve().parents[2] / "data" / "templates" / "ussd"
REGIONS = (
    "addis_ababa",
    "afar",
    "amhara",
    "benishangul_gumuz",
    "central_ethiopia",
    "dire_dawa",
    "gambela",
    "harari",
    "oromia",
    "sidama",
    "somali",
    "south_ethiopia",
    "southwest_ethiopia",
    "tigray",
    "other",
)
GUIDANCE_TOPICS = ("safety_guide", "what_to_do_now", "nearest_services", "helplines")
LANGUAGE_TARGETS: dict[str, Lang] = {f"lang:{language}": language for language in SUPPORTED}


class MenuOption(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    label: str = Field(min_length=1, max_length=80)
    target: str = Field(
        pattern=r"^(?:[a-z][a-z0-9_]{1,63}|lang:(?:en|am|om|ti)|region:[a-z_]+|exit)$"
    )


class MenuNode(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    prompt: str | None = None
    guidance_topic: str | None = None
    choices: dict[str, MenuOption] = Field(default_factory=dict)
    back: str | None = None


class GuidanceEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    text: str = Field(min_length=1, max_length=1000)
    audio_id: str = Field(pattern=r"^[a-z0-9_]{3,80}$")
    needs_native_review: bool = False


class UssdLanguageFile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    language: Lang
    needs_native_review: bool
    invalid_choice: str
    exit_text: str
    back_label: str
    directory_unverified: str
    no_regional_services: str
    nodes: dict[str, MenuNode]
    guidance: dict[str, GuidanceEntry]


class SessionState(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    language: Lang


class UssdCatalog:
    """Loads reviewed language files from the required `data/templates/ussd` tree."""

    def __init__(self, root: Path = USSD_DIR) -> None:
        self.root = root
        self._cache: dict[Lang, UssdLanguageFile] = {}

    def get(self, language: Lang) -> UssdLanguageFile:
        if language not in self._cache:
            path = self.root / f"{language}.yaml"
            raw = yaml.safe_load(path.read_text(encoding="utf-8"))
            template = UssdLanguageFile.model_validate(raw)
            if template.language != language:
                raise ValueError("USSD template language does not match its filename")
            self._validate_targets(template)
            self._cache[language] = template
        return self._cache[language]

    @staticmethod
    def _validate_targets(template: UssdLanguageFile) -> None:
        if "main" not in template.nodes or "language" not in template.nodes:
            raise ValueError("USSD template must contain main and language nodes")
        if set(template.guidance) != set(GUIDANCE_TOPICS):
            raise ValueError("USSD guidance topics do not match the channel contract")
        for node in template.nodes.values():
            if node.guidance_topic and node.guidance_topic not in template.guidance:
                raise ValueError("USSD node references an unknown guidance topic")
            if node.back and node.back not in template.nodes:
                raise ValueError("USSD node references an unknown back target")
            for option in node.choices.values():
                target = option.target
                if target.startswith("lang:"):
                    if target.split(":", 1)[1] not in SUPPORTED:
                        raise ValueError("USSD node references an unsupported language")
                elif target.startswith("region:"):
                    if target.split(":", 1)[1] not in REGIONS:
                        raise ValueError("USSD node references an unknown region")
                elif target not in ("exit",) and target not in template.nodes:
                    raise ValueError("USSD node references an unknown target")


class UssdResult(BaseModel):
    response: str
    language: Lang
    needs_native_review: bool
    audio_id: str | None = None


def _session_key(pepper: bytes, session_id: str, phone_hash: str) -> str:
    payload = b"ussd-session:" + session_id.encode() + b":" + phone_hash.lower().encode()
    digest = hmac.new(pepper, payload, hashlib.sha256).hexdigest()
    return f"ussd:{digest}"


def _services_for_region(region: str | None) -> list[GuidanceServiceOut]:
    services = referral_directory().values()
    selected = [
        item
        for item in services
        if item.region == "national" or (region is not None and item.region == region)
    ]
    return [
        GuidanceServiceOut(
            name=item.name,
            kind=item.kind,
            region=item.region,
            contact=item.contact,
            verified=item.verified,
        )
        for item in selected
    ]


def _render_node(
    catalog: UssdCatalog, language: Lang, node_name: str
) -> tuple[str, str | None, bool]:
    template = catalog.get(language)
    if node_name.startswith("region:"):
        region = node_name.split(":", 1)[1]
        guidance = template.guidance["nearest_services"]
        services = _services_for_region(region)
        regional_verified = any(
            item.region == region and item.verified for item in referral_directory().values()
        )
        lines = [guidance.text]
        if not regional_verified:
            lines.append(template.no_regional_services)
        if any(not item.verified for item in services):
            lines.append(template.directory_unverified)
        if services:
            lines.extend(f"{item.name}: {item.contact}" for item in services)
        lines.append(f"0. {template.back_label}")
        needs_review = template.needs_native_review or guidance.needs_native_review
        return "\n".join(lines), guidance.audio_id, needs_review

    node = template.nodes[node_name]
    if node.guidance_topic:
        guidance = template.guidance[node.guidance_topic]
        lines = [guidance.text]
        if node.guidance_topic == "helplines":
            services = _services_for_region(None)
            if any(not item.verified for item in services):
                lines.append(template.directory_unverified)
            if services:
                lines.extend(f"{item.name}: {item.contact}" for item in services)
        lines.append(f"0. {template.back_label}")
        return (
            "\n".join(lines),
            guidance.audio_id,
            template.needs_native_review or guidance.needs_native_review,
        )
    lines = [node.prompt or ""]
    for key, option in node.choices.items():
        lines.append(f"{key}. {option.label}")
    if node.back:
        lines.append(f"0. {template.back_label}")
    return "\n".join(lines), None, template.needs_native_review


async def handle_ussd(
    redis: Redis,
    catalog: UssdCatalog,
    settings: Settings,
    *,
    session_id: str,
    phone_hash: str,
    text_path: str,
    initial_language: Lang = "en",
) -> UssdResult:
    """Interpret a numeric menu path; persist only the locale with a bounded TTL."""
    key = _session_key(pepper_bytes(settings), session_id, phone_hash)
    try:
        raw_state = await redis.get(key)
    except (RedisError, OSError):
        raise ProblemError(503, "channel_session_unavailable") from None

    language = initial_language
    if raw_state is not None:
        try:
            language = SessionState.model_validate_json(raw_state).language
        except ValidationError:
            raise ProblemError(503, "channel_session_invalid") from None

    node_name = "main"
    invalid = False
    parts = text_path.split("*") if text_path else []
    for part in parts:
        template = catalog.get(language)
        if node_name.startswith("region:"):
            if part == "0":
                node_name = "main"
                continue
            invalid = True
            break
        node = template.nodes.get(node_name)
        if node is None:
            invalid = True
            break
        if part == "0" and node.back:
            node_name = node.back
            continue
        option = node.choices.get(part)
        if option is None:
            invalid = True
            break
        target = option.target
        if target == "exit":
            try:
                await redis.delete(key)
            except (RedisError, OSError):
                raise ProblemError(503, "channel_session_unavailable") from None
            return UssdResult(
                response=f"END {template.exit_text}",
                language=language,
                needs_native_review=template.needs_native_review,
            )
        if target.startswith("lang:"):
            selected_language = LANGUAGE_TARGETS.get(target)
            if selected_language is None:
                raise ProblemError(500, "channel_template_invalid")
            language = selected_language
            node_name = "main"
        else:
            node_name = target

    template = catalog.get(language)
    rendered, audio_id, needs_review = _render_node(catalog, language, node_name)
    if invalid:
        rendered = f"{template.invalid_choice}\n{rendered}"
    try:
        await redis.set(
            key,
            SessionState(language=language).model_dump_json(),
            ex=settings.ussd_session_ttl_s,
        )
    except (RedisError, OSError):
        raise ProblemError(503, "channel_session_unavailable") from None
    return UssdResult(
        response=f"CON {rendered}",
        language=language,
        needs_native_review=needs_review,
        audio_id=audio_id,
    )

"""Strict, content-free request and response schemas for low-bandwidth channels."""

from __future__ import annotations

import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.i18n import Lang

PhoneHash = str
UssdPath = str
UssdKeyword = Literal["HELP", "GUIDE", "NOW", "SERVICES", "HELPLINE", "EN", "AM", "OM", "TI"]


class UssdCallbackIn(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    session_id: str = Field(
        alias="sessionId", min_length=1, max_length=128, pattern=r"^[A-Za-z0-9._:-]+$"
    )
    phone_hash: PhoneHash = Field(alias="phoneHash", pattern=r"^[0-9a-fA-F]{64}$")
    text: UssdPath = Field(default="", max_length=64, pattern=r"^(?:\d+(?:\*\d+)*)?$")


class UssdSimulatorIn(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    session_id: uuid.UUID | None = Field(default=None, alias="sessionId")
    language: Lang = "am"
    text: UssdPath = Field(default="", max_length=64, pattern=r"^(?:\d+(?:\*\d+)*)?$")


class UssdSimulatorOut(BaseModel):
    session_id: uuid.UUID = Field(alias="sessionId")
    response: str
    language: Lang
    synthetic: Literal[True] = True
    needs_native_review: bool
    audio_id: str | None = None


class SmsIn(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    phone_hash: PhoneHash = Field(alias="phoneHash", pattern=r"^[0-9a-fA-F]{64}$")
    keyword: UssdKeyword = Field(alias="text")

    @field_validator("keyword", mode="before")
    @classmethod
    def _normalize_keyword(cls, value: object) -> object:
        return value.strip().upper() if isinstance(value, str) else value


class SmsOut(BaseModel):
    text: str
    language: Lang
    guidance_only: Literal[True] = True
    needs_native_review: bool


class GuidanceServiceOut(BaseModel):
    name: str
    kind: str
    region: str
    contact: str
    verified: bool


class GuidanceTopicOut(BaseModel):
    topic: str
    language: Lang
    text: str
    audio_id: str
    audio_available: Literal[False] = False
    needs_native_review: bool
    services: list[GuidanceServiceOut] = Field(default_factory=list)

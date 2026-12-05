"""Request and response models for org-scoped Impunity Map analytics."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict

AbuseType = Literal[
    "sextortion", "threat", "harassment", "doxxing_threat", "stalking", "impersonation", "other"
]
Severity = Literal["low", "medium", "high", "critical"]
Platform = Literal[
    "facebook", "instagram", "tiktok", "telegram", "whatsapp", "x", "youtube", "other"
]
CoarseRegion = Literal[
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
]
Language = Literal["am", "om", "en", "ti"]
DataSource = Literal["synthetic", "observed", "mixed", "none"]


class InsightContributionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    abuse_type: AbuseType
    severity: Severity
    platform: Platform
    region_coarse: CoarseRegion
    language: Language


class InsightOptInOut(BaseModel):
    opted_in: bool = True


class InsightCell(BaseModel):
    dimension: str
    value: str
    week: date | None = None
    count: int
    source: Literal["synthetic", "observed", "mixed"]
    synthetic: bool


class InsightOverviewOut(BaseModel):
    dimensions: list[InsightCell]
    data_source: DataSource
    synthetic_data_included: bool
    k_anon_min: int


class InsightTrendsOut(BaseModel):
    dimensions: list[InsightCell]
    data_source: DataSource
    synthetic_data_included: bool
    k_anon_min: int


class InsightFunnelOut(BaseModel):
    reported: int | None
    referred: int | None
    resolved: int | None
    suppressed: bool
    data_source: Literal["observed"] = "observed"
    synthetic_data_included: bool = False
    k_anon_min: int

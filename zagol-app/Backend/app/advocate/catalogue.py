"""Reviewed data files for the advocate portal: referral directory and action catalogue.

Both are versioned YAML under `data/advocate/`, loaded once and validated strictly. Entries are
`verified: false` until partners confirm them (TODO: verify); the API shows that flag.
"""

from __future__ import annotations

from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Final, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

DATA_DIR: Final = Path(__file__).resolve().parents[2] / "data" / "advocate"
ReferralKind = Literal[
    "police", "police_cyber", "legal_aid", "counselling", "shelter", "one_stop", "helpline"
]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ReferralService(_Strict):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9\-]{1,63}$")
    name: str = Field(min_length=1, max_length=160)
    kind: ReferralKind
    region: str = Field(max_length=64)
    contact: str = Field(max_length=200)
    languages: tuple[str, ...]
    verified: bool
    source: str
    last_verified: date | None = None


class _Directory(_Strict):
    version: int
    entries: tuple[ReferralService, ...]


class CatalogueAction(_Strict):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{1,47}$")
    referral_kinds: tuple[ReferralKind, ...] = ()


class _Catalogue(_Strict):
    version: int
    actions: tuple[CatalogueAction, ...]


@lru_cache(maxsize=4)
def referral_directory(path: Path = DATA_DIR / "referrals.yaml") -> dict[str, ReferralService]:
    data = _Directory.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    return {e.id: e for e in data.entries}


@lru_cache(maxsize=4)
def action_catalogue(path: Path = DATA_DIR / "action_catalogue.yaml") -> dict[str, CatalogueAction]:
    data = _Catalogue.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    return {a.id: a for a in data.actions}

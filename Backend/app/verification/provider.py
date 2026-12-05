"""VerificationProvider interface and SimulatedProvider for Tier 2 ID + liveness (FR-REG-6).

IMPORTANT: `SimulatedProvider` is the ONLY provider enabled by default. It is explicitly
SIMULATED for demos and tests:
- It processes NO real IDs and calls NO external biometric/OCR vendor.
- It reads ONLY synthetic test ID fixtures from `data/verification/synthetic_ids.json`.
- Gender is NEVER inferred from a face: the `sex` field comes strictly from the ID OCR text
  (synthetic fixture in demo mode).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Final, Literal, Protocol

from app.core.errors import ProblemError
from app.core.settings import Settings

DEFAULT_FIXTURES_PATH: Final = (
    Path(__file__).resolve().parents[2] / "data" / "verification" / "synthetic_ids.json"
)
SIMULATED_NOTICE: Final = (
    "SIMULATED PROVIDER ACTIVE: no real IDs are accepted; reads synthetic test fixtures only."
)
LIVENESS_ACTIONS: Final[tuple[str, ...]] = (
    "turn_left",
    "turn_right",
    "blink",
    "nod",
    "raise_eyebrows",
)
CaptureSource = Literal["live_camera", "gallery", "prerecorded"]


@dataclass(frozen=True, slots=True)
class OcrExtraction:
    """Fields extracted by ID OCR only. Gender is never inferred from a face."""

    full_name: str
    date_of_birth: date
    sex: str  # ID sex field only (e.g. "F", "M", "X"); never face-inferred
    fixture_id: str | None = None


@dataclass(frozen=True, slots=True)
class LivenessCheckResult:
    passed: bool
    is_live: bool
    action_matched: bool
    reason_code: str | None = None


@dataclass(frozen=True, slots=True)
class VerificationEvaluation:
    """Result returned by a `VerificationProvider`. Contains no facial gender inference."""

    provider_name: str
    simulated: bool
    ocr: OcrExtraction
    liveness: LivenessCheckResult
    match_score: float


class VerificationProvider(Protocol):
    """Pluggable ID OCR + liveness + selfie-to-ID comparison interface."""

    name: str
    is_simulated: bool

    async def evaluate(
        self,
        *,
        id_image: bytes,
        selfie_image: bytes,
        liveness_challenge: str,
        liveness_action_performed: str,
        capture_source: CaptureSource,
        fixture_id: str | None = None,
    ) -> VerificationEvaluation: ...


@dataclass(frozen=True, slots=True)
class _SyntheticFixture:
    full_name: str
    date_of_birth: date
    sex: str
    liveness_passed: bool
    is_live: bool
    match_score: float


class SimulatedProvider:
    """SIMULATED Tier 2 verification provider for demos and tests.

    This provider is explicitly simulated: it performs no real OCR, no real face matching, and
    never accepts real identity documents. It reads only the synthetic fixture file and checks
    explicit liveness metadata (rejecting pre-recorded/gallery uploads and mismatched challenges).
    Gender is never inferred from a face.
    """

    name: str = "simulated"
    is_simulated: bool = True

    def __init__(self, fixtures_path: Path | None = None) -> None:
        self.fixtures_path = fixtures_path or DEFAULT_FIXTURES_PATH
        self._default_id, self._fixtures = self._load_fixtures(self.fixtures_path)

    @staticmethod
    def _load_fixtures(path: Path) -> tuple[str, dict[str, _SyntheticFixture]]:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if raw.get("synthetic") is not True:
            raise ValueError("Verification fixture file must explicitly declare synthetic=true")
        default_id = str(raw["default_fixture"])
        fixtures: dict[str, _SyntheticFixture] = {}
        for fid, entry in raw["fixtures"].items():
            fixtures[str(fid)] = _SyntheticFixture(
                full_name=str(entry["full_name"]),
                date_of_birth=date.fromisoformat(str(entry["date_of_birth"])),
                sex=str(entry["sex"]),
                liveness_passed=bool(entry["liveness_passed"]),
                is_live=bool(entry["is_live"]),
                match_score=float(entry["match_score"]),
            )
        if default_id not in fixtures:
            raise ValueError("default_fixture missing from synthetic fixtures")
        return default_id, fixtures

    def fixture_ids(self) -> tuple[str, ...]:
        return tuple(self._fixtures.keys())

    async def evaluate(
        self,
        *,
        id_image: bytes,
        selfie_image: bytes,
        liveness_challenge: str,
        liveness_action_performed: str,
        capture_source: CaptureSource,
        fixture_id: str | None = None,
    ) -> VerificationEvaluation:
        chosen_id = fixture_id or self._default_id
        fixture = self._fixtures.get(chosen_id)
        if fixture is None:
            raise ProblemError(
                422,
                "unknown_synthetic_fixture",
                detail="Unknown synthetic test ID fixture.",
            )

        action_matched = liveness_action_performed.strip() == liveness_challenge
        is_live = capture_source == "live_camera" and fixture.is_live
        if capture_source != "live_camera" or not fixture.is_live:
            liveness = LivenessCheckResult(
                passed=False,
                is_live=False,
                action_matched=action_matched,
                reason_code="prerecorded_selfie_rejected",
            )
        elif not action_matched:
            liveness = LivenessCheckResult(
                passed=False,
                is_live=True,
                action_matched=False,
                reason_code="liveness_failed",
            )
        elif not fixture.liveness_passed:
            liveness = LivenessCheckResult(
                passed=False,
                is_live=is_live,
                action_matched=True,
                reason_code="liveness_failed",
            )
        else:
            liveness = LivenessCheckResult(
                passed=True,
                is_live=True,
                action_matched=True,
                reason_code=None,
            )

        return VerificationEvaluation(
            provider_name=self.name,
            simulated=True,
            ocr=OcrExtraction(
                full_name=fixture.full_name,
                date_of_birth=fixture.date_of_birth,
                sex=fixture.sex,
                fixture_id=chosen_id,
            ),
            liveness=liveness,
            match_score=max(0.0, min(1.0, fixture.match_score)),
        )


def build_verification_provider(settings: Settings) -> VerificationProvider:
    """Construct the active VerificationProvider. Only `simulated` is enabled by default."""
    if settings.verification_provider != "simulated":
        raise ValueError(
            f"Unsupported verification_provider={settings.verification_provider!r}; "
            "only SimulatedProvider is enabled."
        )
    path = Path(settings.verification_fixture_path) if settings.verification_fixture_path else None
    return SimulatedProvider(fixtures_path=path)

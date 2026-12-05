"""Detector service: normalize -> langid -> rules -> Stage 1 -> fusion. Pure in-memory, no storage.

`DetectorHolder` lives on `app.state` and loads lazily on first use, so app creation stays cheap.
The Stage-1 artifact is verified (Ed25519 manifest signature + per-file sha256) before use:
- with `STAGE1_PUBLIC_KEY` set, against that pinned key;
- otherwise, outside prod only, against the `signing_key.pub` shipped next to the artifact.
If the artifact is missing or fails verification, detection runs on rules only and says so in
`sources_used`. Nothing here logs content: only event names, sizes and error codes.
"""

from __future__ import annotations

import base64
import gzip
import json
import threading
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from app.ai.fusion import DetectResult, fuse
from app.ai.langid import identify
from app.ai.lexicon import LexiconStore
from app.ai.llm import LLMError, LLMGateway
from app.ai.normalize import NORMALIZATION_VERSION, normalize
from app.ai.redaction import redact
from app.ai.rules import apply_rules
from app.ai.stage1 import (
    MODEL_FILES,
    PUBLIC_KEY_FILE,
    Stage1Error,
    Stage1Model,
    key_id,
    load_stage1,
)
from app.ai.stage2 import Stage2Result, run_stage2
from app.core.logging import get_logger
from app.core.settings import Settings

log = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class Stage1Bundle:
    model: Stage1Model
    manifest_text: str
    signature: str
    key_id: str
    latest_json: bytes  # {manifest, signature, files{name: text}}
    latest_gzip: bytes


def _public_key(settings: Settings, root: Path) -> bytes | None:
    if settings.stage1_public_key:
        return base64.b64decode(settings.stage1_public_key, validate=True)
    if settings.app_env == "prod":
        return None  # prod must pin the key
    path = root / PUBLIC_KEY_FILE
    return base64.b64decode(path.read_text("ascii").strip()) if path.is_file() else None


def load_bundle(settings: Settings) -> Stage1Bundle | None:
    root = Path(settings.stage1_model_dir)
    if not (root / "manifest.json").is_file():
        log.warning("stage1_unavailable", error_code="artifact_missing")
        return None
    try:
        key = _public_key(settings, root)
        if key is None:
            log.error("stage1_unavailable", error_code="public_key_missing")
            return None
        model, raw = load_stage1(root, key)
    except (Stage1Error, OSError, ValueError, KeyError) as exc:
        log.error(
            "stage1_unavailable", error_code="artifact_invalid", error_type=type(exc).__name__
        )
        return None
    files = {n: raw[n].decode("utf-8") for n in MODEL_FILES if n in raw}
    manifest_text = raw["manifest.json"].decode("utf-8")
    signature = raw["manifest.sig"].decode("ascii")
    latest = json.dumps(
        {"manifest": manifest_text, "signature": signature, "key_id": key_id(key), "files": files},
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    log.info("stage1_loaded", version=model.version, size=len(latest))
    return Stage1Bundle(
        model, manifest_text, signature, key_id(key), latest, gzip.compress(latest, mtime=0)
    )


@dataclass(frozen=True, slots=True)
class DeepDetectOutcome:
    result: DetectResult
    degraded: bool
    degraded_reason: str | None
    redaction_counts: dict[str, int]
    unreviewed: bool


class Detector:
    def __init__(self, lexicons: LexiconStore, stage1: Stage1Bundle | None) -> None:
        self.lexicons = lexicons
        self.stage1 = stage1

    def detect(self, text: str) -> DetectResult:
        nt = normalize(text)
        lid = identify(nt)
        lexicon = self.lexicons.get()
        rules = apply_rules(nt, lid, lexicon)
        versions = {"normalization": NORMALIZATION_VERSION, "lexicon": lexicon.version}
        s1 = None
        if self.stage1 is not None:
            model = self.stage1.model
            s1 = model.predict(nt.norm, frozenset(str(c) for c in rules.reason_codes))
            versions["stage1"] = model.version
        return fuse(rules, s1, lid, versions)

    async def detect_deep(
        self,
        text: str,
        gateway: LLMGateway,
        *,
        names_to_hide: Sequence[str] = (),
    ) -> DeepDetectOutcome:
        nt = normalize(text)
        lid = identify(nt)
        lexicon = self.lexicons.get()
        rules = apply_rules(nt, lid, lexicon)
        versions = {"normalization": NORMALIZATION_VERSION, "lexicon": lexicon.version}
        s1 = None
        if self.stage1 is not None:
            model = self.stage1.model
            s1 = model.predict(nt.norm, frozenset(str(c) for c in rules.reason_codes))
            versions["stage1"] = model.version

        red = redact(text, names_to_hide=names_to_hide)
        s2: Stage2Result | None = None
        degraded = False
        degraded_reason: str | None = None
        try:
            s2 = await run_stage2(gateway, red)
            versions["stage2"] = f"{s2.model}:{s2.prompt_version}"
        except LLMError as exc:
            degraded = True
            degraded_reason = exc.error_code
            log.warning("stage2_fallback", error_code=exc.error_code)
        except Exception as exc:
            degraded = True
            degraded_reason = "llm_error"
            log.warning("stage2_fallback", error_type=type(exc).__name__)

        result = fuse(rules, s1, lid, versions, s2=s2)
        return DeepDetectOutcome(
            result=result,
            degraded=degraded,
            degraded_reason=degraded_reason,
            redaction_counts=red.counts,
            unreviewed=lexicon.unreviewed,
        )


class DetectorHolder:
    """Lazy, thread-safe singleton per app."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._lock = threading.Lock()
        self._detector: Detector | None = None

    def get(self) -> Detector:
        if self._detector is None:
            with self._lock:
                if self._detector is None:
                    lexicons = LexiconStore(app_env=self._settings.app_env)
                    self._detector = Detector(lexicons, load_bundle(self._settings))
        return self._detector

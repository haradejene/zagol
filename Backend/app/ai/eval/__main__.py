"""Run the synthetic detection benchmark and emit CI-gated JSON/Markdown reports."""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import sys
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from typing import Any

from sqlalchemy.exc import SQLAlchemyError

from app.ai.eval.dataset import load_benchmark
from app.ai.eval.metrics import calculate_metrics, evaluate_pipeline
from app.ai.eval.registry import (
    ModelArtifactRecord,
    ModelRegistryConflictError,
    register_model_candidate,
)
from app.ai.eval.report import build_report, write_baseline, write_report
from app.ai.lexicon import LEXICON_DIR, load_lexicon
from app.ai.llm import FakeClient, LLMGateway, build_llm_gateway
from app.ai.normalize import NORMALIZATION_VERSION
from app.ai.stage1 import PUBLIC_KEY_FILE, Stage1Error, Stage1Model, load_stage1
from app.ai.stage2 import load_detect_prompt
from app.core.settings import Settings

ROOT = Path(__file__).resolve().parents[3]


def _template_version() -> str:
    directory = ROOT / "data" / "templates"
    files = sorted(directory.glob("*/detect.yaml"))
    if not files:
        raise FileNotFoundError("no detection templates found")
    digest = hashlib.sha256()
    for path in files:
        digest.update(path.relative_to(directory).as_posix().encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\n")
    return digest.hexdigest()


def _load_model(
    directory: Path, public_key_path: Path | None
) -> tuple[Stage1Model, dict[str, Any], str]:
    key_path = public_key_path or directory / PUBLIC_KEY_FILE
    try:
        public_key = base64.b64decode(key_path.read_text(encoding="ascii").strip(), validate=True)
    except OSError as exc:
        raise FileNotFoundError(f"Stage-1 public key not found: {key_path}") from exc
    try:
        model, files = load_stage1(directory, public_key)
    except (Stage1Error, ValueError, KeyError) as exc:
        raise RuntimeError(f"Stage-1 artifact verification failed: {exc}") from exc
    manifest = json.loads(files["manifest.json"])
    signature = files["manifest.sig"].decode("ascii")
    return model, manifest, signature


def _stage2_gateway(mode: str) -> tuple[LLMGateway | None, str]:
    if mode == "off":
        return None, "disabled"
    if mode == "fake":
        return (
            LLMGateway(FakeClient(), enabled=True, model_fast="fake-stage2"),
            "fake-stage2",
        )
    settings = Settings()
    if not settings.llm_enabled:
        raise ValueError("live Stage 2 requires LLM_ENABLED=true")
    if settings.llm_provider != "anthropic":
        raise ValueError("live Stage 2 requires LLM_PROVIDER=anthropic")
    if not settings.llm_api_key.get_secret_value():
        raise ValueError("live Stage 2 requires an API key")
    gateway = build_llm_gateway(settings)
    return gateway, gateway.model_for()


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=Path("data/benchmark/benchmark.jsonl"))
    parser.add_argument("--allow-drafts", action="store_true")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--model-dir", type=Path, default=Path("models/stage1"))
    parser.add_argument("--public-key", type=Path)
    parser.add_argument("--stage2", choices=("off", "fake", "live"), default="off")
    parser.add_argument("--input-rate-per-million", type=float, default=1.0)
    parser.add_argument("--output-rate-per-million", type=float, default=5.0)
    parser.add_argument("--baseline", type=Path, default=Path("data/benchmark/eval_baseline.json"))
    parser.add_argument("--write-baseline", action="store_true")
    parser.add_argument("--register-model", action="store_true")
    parser.add_argument("--report-dir", type=Path, default=Path("reports/eval"))
    parser.add_argument("--date", type=date.fromisoformat, default=date.today())
    return parser


async def _run(args: argparse.Namespace) -> int:
    benchmark = load_benchmark(args.dataset, allow_drafts=args.allow_drafts, limit=args.limit)
    model, manifest, signature = _load_model(args.model_dir, args.public_key)
    lexicon = load_lexicon(LEXICON_DIR, include_proposed=False)
    gateway, stage2_model = _stage2_gateway(args.stage2)
    if args.stage2 == "live":
        input_rate = args.input_rate_per_million
        output_rate = args.output_rate_per_million
    else:
        input_rate = output_rate = 0.0
    evaluation = await evaluate_pipeline(
        benchmark,
        model,
        lexicon,
        gateway=gateway,
        input_rate_per_million=input_rate,
        output_rate_per_million=output_rate,
    )
    metrics = calculate_metrics(evaluation)
    prompt_version = load_detect_prompt()[1]
    versions = {
        "model": model.version,
        "lexicon": lexicon.version,
        "template": _template_version(),
        "prompt": prompt_version,
        "dataset": f"sha256:{benchmark.sha256}",
        "normalization": NORMALIZATION_VERSION,
        "stage2": stage2_model,
    }
    registry_record = {
        "name": "stage1",
        "version": model.version,
        "sha256": manifest["sha256"],
        "signature": signature,
        "created_at": manifest.get("created_at"),
        "active": False,
        "registration_requested": args.register_model,
        "persisted": False,
    }
    if args.register_model:
        try:
            settings = Settings()
            await register_model_candidate(
                settings.database_url,
                ModelArtifactRecord(
                    name=registry_record["name"],
                    version=registry_record["version"],
                    sha256=registry_record["sha256"],
                    signature=registry_record["signature"],
                ),
            )
        except SQLAlchemyError:
            registry_record["persistence_error"] = "database_error"
        except ModelRegistryConflictError:
            registry_record["persistence_error"] = "version_conflict"
        else:
            registry_record["persisted"] = True
    baseline = None
    if args.baseline.is_file() and not args.write_baseline:
        baseline = json.loads(args.baseline.read_text(encoding="utf-8"))
    report = build_report(
        benchmark=benchmark,
        metrics=metrics,
        versions=versions,
        model_registry_record=registry_record,
        stage2_mode=args.stage2,
        report_date=args.date,
        baseline=baseline,
    )
    markdown_path, json_path = write_report(args.report_dir, report)
    if args.write_baseline:
        write_baseline(args.baseline, report)
    sys.stdout.write(f"Evaluation report: {markdown_path}\n")
    sys.stdout.write(f"Evaluation JSON: {json_path}\n")
    sys.stdout.write(f"Gate result: {'PASS' if report['passed'] else 'FAIL'}\n")
    return 0 if report["passed"] else 1


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    import asyncio

    return asyncio.run(_run(args))


if __name__ == "__main__":
    sys.exit(main())

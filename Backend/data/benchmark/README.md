# Benchmark dataset card (AI_SPEC section 12)

**Status: bootstrap. Every row is synthetic. No row is a real message.**

## Purpose

Train and evaluate Stage 1 and the detection pipeline on harms faced by women and girls in Ethiopia
(sextortion, threats, harassment, doxxing, stalking, impersonation) without using anyone's data.

## How it is made

- `scripts/generate_synthetic.py` fills a scenario matrix: category x severity x language/script x
  channel x payment x deadline x quote/real x register (formal/slang), plus hard negatives
  (benign payments, benign photo talk, news, advice, jokes, banter).
- Offline, the `fake` provider uses an English template bank written for this project
  (`scripts/synthetic_bank.py`). For Amharic (Ge'ez and Latin), Afaan Oromoo and Tigrinya it writes
  **briefs** only: native writers write those messages; nothing is machine-invented.
- Drafts go to `drafts/` (git-ignored) with `status: "draft"`; a review CSV goes to
  `reports/synthetic_review/`. Two native reviewers label each row; a third adjudicates.
  `--merge-review` appends approved rows to `benchmark.jsonl` and reports Cohen's kappa.
- Splits are assigned per scenario **family** (one core template), so near-duplicates never cross
  train/val/test. The `test` split is frozen: never train on it.

## Schema (`benchmark.jsonl`)

`{id, text, language, script, categories[], severity, reason_codes[], is_quote_or_report,
source: "synthetic", reviewers[], family_id, split, status}`

## Evaluation

- `make eval` runs the injection, assistant red-team, and privacy suites, then evaluates only
  `split: "test"` through rules, Stage 1, and fusion. Stage 2 is off by default; `EVAL_STAGE2=fake`
  enables the deterministic fake provider, while `EVAL_STAGE2=live` requires `LLM_ENABLED=true`,
  `LLM_PROVIDER=anthropic`, and a configured key.
- When `benchmark.jsonl` is absent, `make eval` generates the same deterministic synthetic draft set
  used for Stage-1 training and labels the report as synthetic and not natively reviewed. It never
  treats drafts as approved benchmark data.
- Reports are written to `reports/eval/<date>.md` and `.json`; they include category x language x
  script metrics, critical precision/recall, hard-negative false-alarm rate, ECE, abstention,
  p50/p95 latency, estimated cost, and model/lexicon/template/prompt/dataset versions.
- The candidate model record is persisted to `model_registry` in CI. Local offline evaluations
  include the same signed-artifact metadata in the report; use `--register-model` when a migrated
  PostgreSQL database is available. Evaluation records are candidates (`active: false`), not
  deployment approvals.
- The CI gates enforce critical recall >= 0.90, critical precision >= 0.75, and hard-negative
  false-alarm rate <= 0.10. Language recall gaps above 0.15 warn. A committed baseline is compared
  only when the evaluation split digest matches; quality regressions over 0.02 fail.
- To intentionally create or refresh a baseline after reviewing the test split and report, run
  `uv run python -m app.ai.eval --dataset <path> --allow-drafts --write-baseline`. A baseline cannot
  be written from a report that fails its gates.

## Limits

- Template data is narrow; models trained on it learn the templates. Bootstrap metrics only show
  the pipeline works end to end. They are not evidence of real-world performance.
- No local-language rows yet; per-language metrics cannot be computed until native writers add them.
- No code-mixed hard negatives yet (they need native writers).

## Ethics

No survivor data, ever (CLAUDE.md hard rule 1). Reviewers see fictional text only, and may skip any
row. Content describing abuse is kept to what is needed to label it.

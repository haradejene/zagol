# Zagol backend tasks. Local targets use uv; migrate/seed run inside the dev api container.
UV        ?= uv
COMPOSE   ?= docker compose
PROFILE   ?= dev
API_SVC   := $(if $(filter prod,$(PROFILE)),api-prod,api)

.DEFAULT_GOAL := help
.PHONY: help install up down logs ps migrate migrate-down seed kb demo-e2e e2e test test-int lint fmt eval stage1 canary performance openapi audit security ci

EVAL_DATA  ?= data/benchmark/benchmark.jsonl
EVAL_STAGE2 ?= off
EVAL_LIMIT ?=
EVAL_REGISTER_MODEL ?= 0

help: ## List targets
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-10s %s\n", $$1, $$2}'

install: ## Create .venv with runtime + dev deps
	$(UV) sync --frozen

up: ## Start the stack (PROFILE=dev|prod) and wait until healthy
	$(COMPOSE) --profile $(PROFILE) up -d --build --wait

down: ## Stop the stack (keeps volumes; use `docker compose down -v` to wipe)
	$(COMPOSE) --profile dev --profile prod down

logs: ## Follow api and worker logs
	$(COMPOSE) --profile $(PROFILE) logs -f

ps: ## Show service status
	$(COMPOSE) --profile $(PROFILE) ps

migrate: ## alembic upgrade head (inside the api container)
	$(COMPOSE) exec $(API_SVC) alembic upgrade head

migrate-down: ## alembic downgrade base: drops every table (dev only)
	$(COMPOSE) exec $(API_SVC) alembic downgrade base

seed: ## Load synthetic demo data (inside the api container)
	$(COMPOSE) exec $(API_SVC) python -m scripts.seed

kb: ## Ingest data/kb into pgvector (inside the api container; idempotent)
	$(COMPOSE) exec $(API_SVC) python -m scripts.ingest_kb

demo-e2e: ## Run the 13-step synthetic SRS demo against configured services
	$(COMPOSE) exec $(API_SVC) python scripts/demo_e2e.py

e2e: ## Run the SRS demo end-to-end integration test (requires live services)
	$(COMPOSE) exec -e RUN_INTEGRATION=1 $(API_SVC) pytest tests/e2e -m integration

test: ## Unit tests (integration tests skip unless RUN_INTEGRATION=1)
	$(UV) run pytest

test-int: ## All tests including integration (needs `make up` and a .env pointing at localhost)
	RUN_INTEGRATION=1 $(UV) run pytest

lint: ## ruff (lint + format check) and mypy --strict
	$(UV) run ruff check .
	$(UV) run ruff format --check .
	$(UV) run mypy

fmt: ## Auto-fix lint and format
	$(UV) run ruff check --fix .
	$(UV) run ruff format .

# stage1: DRAFT bootstrap on synthetic data (S8). Prod exports sign with KEY_FILE=path/to/seed.
stage1: ## Generate synthetic drafts, train and export Stage 1 -> models/stage1, reports/eval
	$(UV) run --group train python -m scripts.generate_synthetic
	$(UV) run --group train python -m scripts.train_stage1 --allow-drafts
	$(UV) run python -m scripts.export_stage1 $(if $(KEY_FILE),--key-file $(KEY_FILE),--ephemeral-key)

eval: ## AI benchmark + red-team suite -> reports/eval/
	@mkdir -p reports/eval
	$(UV) run pytest tests/ai
	$(UV) run pytest tests/privacy -m privacy
	@if [ ! -f models/stage1/manifest.json ]; then $(MAKE) stage1; fi
	@if [ -f "$(EVAL_DATA)" ]; then \
		DATA_PATH="$(EVAL_DATA)"; DRAFT_FLAG=""; \
	else \
		if [ "$(EVAL_DATA)" != "data/benchmark/benchmark.jsonl" ]; then \
			echo "Benchmark not found: $(EVAL_DATA)"; exit 2; \
		fi; \
		$(UV) run --group train python -m scripts.generate_synthetic --seed 7 --samples 2 --name synthetic-en-v1; \
		DATA_PATH="data/benchmark/drafts/synthetic-en-v1.jsonl"; DRAFT_FLAG="--allow-drafts"; \
	fi; \
	LIMIT_ARG="$(if $(EVAL_LIMIT),--limit $(EVAL_LIMIT),)"; \
	REGISTRY_ARG="$(if $(filter 1 true,$(EVAL_REGISTER_MODEL)),--register-model,)"; \
	$(UV) run python -m app.ai.eval --dataset "$$DATA_PATH" $$DRAFT_FLAG $$LIMIT_ARG \
		--stage2 "$(EVAL_STAGE2)" $$REGISTRY_ARG

canary: ## Privacy canary across logs, DB, Redis, storage and job payloads (requires make up)
	RUN_INTEGRATION=1 $(UV) run pytest tests/privacy tests/integration/privacy -m privacy

performance: ## Run latency smoke checks and write a JUnit report
	mkdir -p reports/security
	$(UV) run pytest tests/unit/ai/test_detect_api.py tests/privacy/test_screenshot_canary.py tests/unit/test_telegram_bot.py tests/unit/vault/test_packs.py -m performance -o junit_family=legacy --junitxml=reports/security/performance-smoke.xml

openapi: ## Export docs/openapi.json
	$(UV) run python -m scripts.export_openapi

audit: ## pip-audit over the locked dependency tree
	$(UV) export --frozen --all-groups --no-emit-project --format requirements-txt -o .audit-requirements.txt --quiet
	$(UV) run pip-audit --disable-pip --require-hashes -r .audit-requirements.txt
	@rm -f .audit-requirements.txt

security: ## bandit static analysis on app/
	$(UV) run bandit -q -c pyproject.toml -r app
	$(UV) run python scripts/check_secrets.py

ci: lint test security audit eval performance ## Everything CI runs (except integration)

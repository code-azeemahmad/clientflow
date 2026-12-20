# ClientFlow task runner. Run `make` or `make help` to list targets.
# Backend: apps/api (uv). Frontend: apps/web (pnpm). Local stack: infra/compose/compose.dev.yml.

SHELL := bash
.SHELLFLAGS := -eu -o pipefail -c
.DEFAULT_GOAL := help

API_DIR   := apps/api
WEB_DIR   := apps/web
COMPOSE   := docker compose -f infra/compose/compose.dev.yml
PNPM_WEB  := pnpm --dir $(WEB_DIR)
PSQL_USER := clientflow_owner
DB_NAME   := clientflow

.PHONY: help dev down dev-key migrate seed-dev psql test test-web e2e lint lint-api lint-web \
	typecheck typecheck-api typecheck-web check hooks openapi

help: ## List available targets
	@awk 'BEGIN {FS = ":.*## "; printf "Usage: make <target>\n\nTargets:\n"} \
		/^[a-zA-Z0-9_-]+:.*## / {printf "  \033[36m%-12s\033[0m %s\n", $$1, $$2}' $(MAKEFILE_LIST)

# --- Local stack ----------------------------------------------------------

COMPOSE_ENV := infra/compose/.env

$(COMPOSE_ENV):
	@echo "Missing $(COMPOSE_ENV). Create it once with:" >&2
	@echo "  cp infra/compose/.env.example $(COMPOSE_ENV)" >&2
	@exit 1

dev: $(COMPOSE_ENV) ## Start the local stack (web :3000, api :8000, mailpit :8025)
	$(COMPOSE) up --build

down: $(COMPOSE_ENV) ## Stop the local stack
	$(COMPOSE) down

dev-key: ## Print a new FIELD_ENCRYPTION_KEY for apps/api/.env (local dev; never commit it)
	@cd $(API_DIR) && uv run --locked python -c "from cryptography.fernet import Fernet; print('FIELD_ENCRYPTION_KEY=' + Fernet.generate_key().decode())"

migrate: $(COMPOSE_ENV) ## Apply Alembic migrations (owner role, via MIGRATIONS_DATABASE_URL)
	$(COMPOSE) exec api alembic upgrade head

# TODO(T7.5): app.seed.dev does not exist yet; build it on the demo dataset (seed/demo_dataset.json).
# New firms already get the system templates at sign-up (T3.2).
seed-dev: $(COMPOSE_ENV) ## Seed a dev firm with sample data
	$(COMPOSE) exec api python -m app.seed.dev

psql: $(COMPOSE_ENV) ## Open psql in the dev database (PSQL_USER=clientflow_owner by default)
	$(COMPOSE) exec postgres psql -U $(PSQL_USER) -d $(DB_NAME)

# --- Tests ----------------------------------------------------------------

test: ## Backend tests (pytest + testcontainers; Docker must be running)
	cd $(API_DIR) && uv run --locked pytest

test-web: ## Frontend unit tests (vitest)
	$(PNPM_WEB) test

e2e: ## Playwright E2E against the local stack (run `make dev` first)
	$(PNPM_WEB) exec playwright test

# --- Quality --------------------------------------------------------------

lint: lint-api lint-web ## Lint + format check (ruff, eslint, prettier)

lint-api:
	cd $(API_DIR) && uv run --locked ruff check . && uv run --locked ruff format --check .

lint-web:
	$(PNPM_WEB) lint && $(PNPM_WEB) exec prettier --check .

typecheck: typecheck-api typecheck-web ## Type check (mypy strict, tsc)

typecheck-api:
	cd $(API_DIR) && uv run --locked mypy  # files from pyproject: app/, alembic/helpers/, evals/

typecheck-web:
	$(PNPM_WEB) typecheck

check: lint typecheck test test-web ## Everything except e2e (run before every PR)

hooks: ## Install git pre-commit hooks (convenience only; CI is the gate)
	pre-commit install

# --- Contract -------------------------------------------------------------

# Generated files: never edit by hand. CI (web job) runs this and fails on any diff.
openapi: ## Export contracts/openapi.json and regenerate the RTK Query client
	cd $(API_DIR) && uv run --locked python scripts/export_openapi.py
	$(PNPM_WEB) exec rtk-query-codegen-openapi openapi-config.mjs

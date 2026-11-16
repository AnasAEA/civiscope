.DEFAULT_GOAL := help
SHELL := /bin/bash

API_DIR := apps/api
WEB_DIR := apps/web
PNPM := corepack pnpm

export COREPACK_ENABLE_DOWNLOAD_PROMPT := 0
export NEXT_TELEMETRY_DISABLED := 1

.PHONY: help setup dev test lint format build smoke corpus down

help: ## Show the available commands
	@grep -hE '^[a-z]+:.*## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*## "}; {printf "  make %-8s %s\n", $$1, $$2}'

setup: ## Install dependencies from the lockfiles and create .env if missing
	@scripts/check-prereqs.sh
	@[ -f .env ] || { cp .env.example .env; echo "Created .env from .env.example"; }
	cd $(API_DIR) && uv sync --locked
	@$(API_DIR)/.venv/bin/python scripts/configure-local.py
	cd $(WEB_DIR) && $(PNPM) install --frozen-lockfile

dev: ## Migrate Postgres and start the API, fixture worker and web app
	@scripts/dev.sh

test: ## Run the backend tests
	cd $(API_DIR) && uv run --locked pytest

lint: ## Run linters, type checks and the repository safety check
	cd $(API_DIR) && uv run --locked ruff check . && uv run --locked ruff format --check .
	cd $(WEB_DIR) && $(PNPM) lint && $(PNPM) typecheck
	@scripts/check-repo-safety.sh

format: ## Format the backend code and apply safe lint fixes
	cd $(API_DIR) && uv run --locked ruff format . && uv run --locked ruff check --fix .

build: ## Build the web app for production
	cd $(WEB_DIR) && $(PNPM) build

smoke: ## Boot the whole stack on spare ports and check it end to end
	@scripts/smoke.sh

corpus: ## Check data/synthetic manifests against their files (FAMILY=name for one)
	cd $(API_DIR) && uv run --locked python -m civiscope_api.corpus_check $(FAMILY)

down: ## Stop Postgres (its data is kept)
	docker compose down

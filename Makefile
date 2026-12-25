SHELL := /bin/sh
COMPOSE ?= $(shell if docker compose version >/dev/null 2>&1; then printf 'docker compose'; else printf 'docker-compose'; fi)

.PHONY: install dev infra-up infra-down test lint typecheck format worker-check migrate smoke scenario scenario-latency scenario-pool scenario-checkout-pool scenario-regression eval-correlation benchmark-scenarios

install:
	cd apps/backend && uv sync --all-groups
	cd apps/simulator && uv sync --all-groups
	cd apps/web && pnpm install --frozen-lockfile

dev:
	$(COMPOSE) up --build

infra-up:
	$(COMPOSE) up -d postgres redis otel-collector prometheus loki tempo grafana

infra-down:
	$(COMPOSE) down

test:
	cd apps/backend && uv run pytest
	cd apps/simulator && uv run pytest
	cd apps/web && pnpm test

lint:
	cd apps/backend && uv run ruff check src tests migrations
	cd apps/simulator && uv run ruff check src tests
	cd apps/web && pnpm lint

typecheck:
	cd apps/backend && uv run mypy src
	cd apps/simulator && uv run mypy src
	cd apps/web && pnpm typecheck

format:
	cd apps/backend && uv run ruff format src tests migrations
	cd apps/simulator && uv run ruff format src tests

worker-check:
	$(COMPOSE) exec -T backend uv run python -c 'from spur.workers.celery_app import ping; result = ping.delay(); print(result.get(timeout=15))'

migrate:
	$(COMPOSE) exec -T backend uv run alembic upgrade head

smoke:
	./scripts/smoke-check.sh

SCENARIO ?= payment_latency
scenario:
	cd apps/simulator && uv run python ../../scripts/run_scenario.py $(SCENARIO)

scenario-latency:
	$(MAKE) scenario SCENARIO=payment_latency

scenario-pool:
	$(MAKE) scenario SCENARIO=database_pool_exhaustion

scenario-regression:
	$(MAKE) scenario SCENARIO=deployment_regression

scenario-checkout-pool:
	$(MAKE) scenario SCENARIO=checkout_database_pool_exhaustion

EVAL_SCENARIO ?= payment_latency
INCIDENT_ID ?=
RUN_ID ?=
EVAL_K ?= 10
eval-correlation:
	cd apps/simulator && uv run python ../../scripts/evaluate_correlation.py $(EVAL_SCENARIO) $(INCIDENT_ID) $(RUN_ID) --k $(EVAL_K)

benchmark-scenarios:
	cd apps/simulator && uv run python ../../scripts/benchmark_scenarios.py

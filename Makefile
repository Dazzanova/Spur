SHELL := /bin/sh

.PHONY: install dev infra-up infra-down test lint typecheck format worker-check migrate smoke scenario scenario-latency scenario-pool scenario-regression

install:
	cd apps/backend && uv sync --all-groups
	cd apps/simulator && uv sync --all-groups
	cd apps/web && pnpm install --frozen-lockfile

dev:
	docker compose up --build

infra-up:
	docker compose up -d postgres redis otel-collector prometheus loki tempo grafana

infra-down:
	docker compose down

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
	docker compose exec -T backend uv run python -c 'from spur.workers.celery_app import ping; result = ping.delay(); print(result.get(timeout=15))'

migrate:
	docker compose exec -T backend uv run alembic upgrade head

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

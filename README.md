# Spur

**Intelligent Production Incident Investigation System** — an engineering foundation for investigating failures across application logs, metrics, and distributed traces. Spur is designed to complement existing observability systems, not replace them.

## Problem

Production incidents rarely live in one signal: a slow API may be caused by a downstream timeout, a database stall, or a failed dependency. Spur will correlate operational evidence, reconstruct timelines, and support evidence-backed investigations. This initialization lays down the runtime and telemetry environment; it does not yet implement incident analysis or AI features.

## Architecture

The Spur backend is a modular FastAPI monolith. The separately deployed e-commerce simulator has a gateway, checkout, payment, and inventory service, so incident behavior can be reproduced without adding services to Spur itself. OTLP sends traces and structured logs through the OpenTelemetry Collector to Tempo and Loki. Prometheus scrapes application metrics. PostgreSQL (pgvector-enabled) stores application data; Redis backs Celery.

```mermaid
flowchart LR
  Browser[React UI] --> API[FastAPI modular monolith]
  API --> PG[(PostgreSQL + pgvector)]
  API --> Redis[(Redis)]
  Worker[Celery worker] --> Redis
  Client[Simulator client] --> Gateway[API Gateway]
  Gateway --> Checkout[Checkout]
  Checkout --> Payment[Payment]
  Checkout --> Inventory[Inventory]
  Gateway -. OTLP traces and logs .-> Collector[OpenTelemetry Collector]
  Checkout -. OTLP .-> Collector
  Payment -. OTLP .-> Collector
  Inventory -. OTLP .-> Collector
  API -. OTLP .-> Collector
  Collector --> Tempo[Tempo]
  Collector --> Loki[Loki]
  Prometheus[Prometheus] -->|scrape /metrics| API
  Prometheus -->|scrape /metrics| Gateway
  Prometheus -->|scrape /metrics| Checkout
  Prometheus -->|scrape /metrics| Payment
  Prometheus -->|scrape /metrics| Inventory
  Grafana[Grafana] --> Prometheus
  Grafana --> Loki
  Grafana --> Tempo
```

## Stack

- Python 3.12+, FastAPI, Pydantic Settings, SQLAlchemy 2, Alembic, Celery, `uv`
- PostgreSQL 16 with pgvector, Redis 7
- React 19, TypeScript, Vite, `pnpm`
- OpenTelemetry Python SDK and Collector, Prometheus, Loki 3, Tempo 2, Grafana
- Docker Compose, pytest, Ruff, mypy, ESLint, Vitest

Python dependencies are locked in `apps/backend/uv.lock` and `apps/simulator/uv.lock`; browser dependencies are locked in `apps/web/pnpm-lock.yaml`.

## Repository

```text
apps/backend/       FastAPI modular monolith, migrations, tests
apps/simulator/     One service-role application run as four independent processes
apps/web/           React/TypeScript status overview
infrastructure/     Compose Dockerfiles and observability configuration
scripts/            Local helper scripts
docs/               Architecture, development, observability, simulator, ADRs
```

See [architecture](docs/architecture.md), [development](docs/development.md), [observability](docs/observability.md), and [simulator](docs/simulator.md) for implementation details.

## Prerequisites

- Docker Engine with the Compose plugin
- Python 3.12 or later and [uv](https://docs.astral.sh/uv/)
- Node.js 22+ and pnpm 9+ (pnpm 12 works with Node 22)
- `make` is recommended for common commands

## Setup and start

```bash
cp .env.example .env       # optional for local defaults; change passwords for shared environments
make install               # install locked Python and frontend dependencies
make dev                   # build and start the complete Compose stack
```

Wait for containers to become healthy, then try the simulator flow:

```bash
curl -sS -X POST http://localhost:8080/checkout \
  -H 'content-type: application/json' \
  -d '{"order_id":"demo-42","sku":"widget","quantity":1,"amount":42.5}'
```

Expected response has `status: confirmed`, an approved payment, and a reserved inventory item. To run only the data/observability infrastructure and its scrape targets use `make infra-up`. Stop services with `make infra-down` (named volumes remain); `docker compose down -v` removes local data.

The Compose bind mounts are restricted to `127.0.0.1`. If local port `5432` is occupied, set `POSTGRES_HOST_PORT` in `.env` to an available port. See `.env.example` for local-only development values; do not use those values outside a private local machine.

## Local URLs

| Service | URL |
|---|---|
| Spur web UI | http://localhost:5173 |
| Backend API / OpenAPI | http://localhost:8000 / http://localhost:8000/docs |
| Gateway / Checkout / Payment / Inventory | http://localhost:8080 / `:8081` / `:8082` / `:8083` |
| Grafana | http://localhost:3000 (default local admin credentials from `.env.example`) |
| Prometheus | http://localhost:9090 |
| Loki API | http://localhost:3100 |
| Tempo API | http://localhost:3200 |
| PostgreSQL / Redis | `localhost:5432` / `localhost:6379` |
| OTLP receiver (gRPC / HTTP) | `localhost:4317` / `localhost:4318` |

The overview dashboard and Prometheus, Loki, and Tempo datasources are provisioned in Grafana. The web page reports backend and simulator liveness; infrastructure backend readiness is available at `/health/ready`.

## Development

```bash
make test       # backend, simulator, and frontend tests
make lint       # Ruff and ESLint
make typecheck  # mypy and TypeScript
make format     # Ruff format
make worker-check  # enqueue and await the Celery ping task (stack must be running)
make migrate       # apply Alembic migrations (stack must be running)
make smoke         # backend readiness + end-to-end simulator check
```

For host-based backend and simulator development, run `uv sync --all-groups` from each app directory and use `uv run uvicorn ...`; the default host URLs target local database/Redis and a local OTLP Collector. Frontend can run with `cd apps/web && pnpm dev`. See [development workflow](docs/development.md) for details.

## Roadmap

1. Establish stable telemetry ingestion and simulator-driven incident scenarios.
2. Add service/resource and cross-signal correlation models and timeline APIs.
3. Build incident persistence, historical evidence and investigation lifecycle.
4. Add runbook and incident retrieval only when data model and workflows are defined.
5. Introduce a tool-calling investigator and evidence-linked reports, then replay/evaluation.

AI agents, RAG, embeddings, remediation, authentication, and tenant isolation are intentionally out of scope for this initialization.

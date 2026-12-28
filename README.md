<h1 align="center">Spur</h1>

<p align="center">
  <strong>An Engineering Foundation for Intelligent Production Incident Investigation</strong>
</p>

<p align="center">
  Investigate production failures across application logs, metrics, and distributed traces.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white" alt="Python 3.12+" />
  <img src="https://img.shields.io/badge/FastAPI-Framework-009688?logo=fastapi&logoColor=white" alt="FastAPI" />
  <img src="https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white" alt="PostgreSQL" />
  <img src="https://img.shields.io/badge/Redis-7-DC382D?logo=redis&logoColor=white" alt="Redis" />
  <img src="https://img.shields.io/badge/OpenTelemetry-Observability-000000?logo=opentelemetry&logoColor=white" alt="OpenTelemetry" />
  <img src="https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white" alt="Docker Compose" />
</p>

<p align="center">
  <img src="https://img.shields.io/github/actions/workflow/status/Dazzanova/Spur/ci.yml?label=CI" alt="CI Status" />
  <img src="https://img.shields.io/github/last-commit/Dazzanova/Spur" alt="Last commit" />
  <img src="https://img.shields.io/github/commit-activity/m/Dazzanova/Spur" alt="Monthly commit activity" />
  <img src="https://img.shields.io/github/license/Dazzanova/Spur" alt="License" />
</p>

---

## Overview

Production incidents rarely originate from a single point of failure. A slow API might be caused by a downstream timeout, a database stall, or a failing dependency. Identifying the actual cause requires connecting evidence across multiple services and observability signals.

**Spur is a production incident investigation system designed to correlate operational evidence, reconstruct incident timelines, and support evidence-backed investigations.** It complements existing observability platforms rather than replacing them.

Spur provides a modular backend, a distributed e-commerce simulator, and an integrated observability stack. Its deterministic correlation engine collects logs, metrics, traces, and deployment events to identify related evidence and reconstruct incident timelines. An optional, user-triggered OpenAI integration produces read-only investigation summaries linked to the correlated evidence.

## Architecture

Spur uses a **modular FastAPI monolith** for its core backend. A separately deployed e-commerce simulator provides a distributed environment in which service failures and operational behavior can be reproduced.

The observability pipeline collects traces and structured logs through the OpenTelemetry Collector, forwarding them to Tempo and Loki. Prometheus independently scrapes application metrics, while Grafana provides a unified view of the observability stack.

PostgreSQL with pgvector stores application data, and Redis provides the backing store for Celery background workers.

### System Architecture

```mermaid
flowchart LR
  Browser[React UI] --> API[FastAPI modular monolith]
  API --> PG[(PostgreSQL + pgvector)]
  API --> Redis[(Redis)]
  API -->|user-requested summary| OpenAI[OpenAI API]
  Worker[Celery correlation worker] --> Redis
  Worker --> PG
  Worker --> Prometheus[Prometheus HTTP API]
  Worker --> Loki[Loki HTTP API]
  Worker --> Tempo[Tempo HTTP API]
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

### Architecture Decisions

| Component | Responsibility |
|---|---|
| FastAPI modular monolith | Core application backend and API |
| E-commerce simulator | Reproducible distributed service environment |
| PostgreSQL + pgvector | Application data storage |
| Redis | Celery task broker and supporting infrastructure |
| Celery | Background task execution |
| OpenTelemetry Collector | Collection and forwarding of telemetry |
| Prometheus | Application metrics collection |
| Loki | Structured log storage |
| Tempo | Distributed trace storage |
| Grafana | Unified observability dashboards |
| React + TypeScript | Service health and incident correlation UI |

The simulator runs as four independent processes: gateway, checkout, payment, and inventory. These are separate from Spur's own backend services.

## Current Implementation

The current foundation includes:

- **Modular backend:** FastAPI application with database integration, migrations, configuration management, and tests.
- **Distributed simulator:** Gateway, checkout, payment, and inventory processes for reproducing service interactions.
- **Controlled fault scenarios:** Reproducible payment-latency, Spur API database-pool exhaustion, and payment deployment-regression scenarios.
- **Telemetry connectors:** Bounded Prometheus, Loki, and Tempo queries plus deployment-event collection, normalized into a shared evidence model.
- **Correlation engine:** Metric anomaly detection, trace-derived dependencies, temporal and deployment associations, explainable relationship scores, and incident timelines.
- **Evidence persistence:** Incident metadata, evidence references, anomalies, relationships, and correlation-run status stored in PostgreSQL; raw telemetry remains in its source backends.
- **Background processing:** Correlation runs execute through Celery workers backed by Redis.
- **Web interface:** React UI for service health, incident creation, correlation runs, timelines, anomalies, dependencies, evidence relationships, and cited AI summaries.
- **AI-assisted investigation:** Opt-in OpenAI summaries for completed runs, with every generated summary and finding validated against evidence IDs and linked citations.
- **Local development environment:** Docker Compose infrastructure with health checks, provisioned Grafana datasources, and development commands.

> **Development status:** Spur provides deterministic evidence correlation and optional cited AI summaries, not root-cause proof. RAG, authentication, and automated remediation are not implemented.

## Technology Stack

| Layer | Technologies |
|---|---|
| Backend | Python 3.12+, FastAPI, Pydantic Settings |
| Database | PostgreSQL 16, pgvector |
| ORM & Migrations | SQLAlchemy 2, Alembic |
| Background Processing | Celery, Redis 7 |
| Frontend | React 19, TypeScript, Vite |
| Package Management | uv, pnpm |
| Observability | OpenTelemetry Python SDK, OpenTelemetry Collector |
| Metrics | Prometheus |
| Logging | Loki 3 |
| Distributed Tracing | Tempo 2 |
| Dashboards | Grafana |
| Infrastructure | Docker Compose |
| Testing & Quality | pytest, Ruff, mypy, ESLint, Vitest |

Python dependencies are locked in `apps/backend/uv.lock` and `apps/simulator/uv.lock`. Browser dependencies are locked in `apps/web/pnpm-lock.yaml`.

## Repository Structure

```text
spur/
├── apps/
│   ├── backend/        # FastAPI modular monolith, migrations, tests
│   ├── simulator/      # Service-role application, four independent processes
│   └── web/            # React/TypeScript status overview
│
├── infrastructure/     # Compose, Dockerfiles, observability configuration
├── scripts/            # Local helper scripts
├── docs/               # Architecture, development, observability,
│                       # simulator documentation and ADRs
│
└── ...
```

For deeper implementation details:

- [Architecture](docs/architecture.md)
- [Development workflow](docs/development.md)
- [Observability](docs/observability.md)
- [Simulator](docs/simulator.md)

## Getting Started

### Prerequisites

- Docker Engine with the Compose plugin
- Python 3.12 or later
- [uv](https://docs.astral.sh/uv/)
- Node.js 22+
- pnpm 9+ (pnpm 12 also works with Node 22)
- `make` (recommended for common development commands)

### Installation

Clone the repository and enter its directory.

```bash
git clone https://github.com/Dazzanova/Spur.git
cd spur
```

Configure the local environment and start the stack:

```bash
cp .env.example .env
make install
make dev
```

- `make install` installs locked Python and frontend dependencies.
- `make dev` builds and starts the complete Docker Compose stack.

Wait for containers to become healthy before testing the simulator.

### Verify the Simulator

Send a checkout request through the API gateway:

```bash
curl -sS -X POST http://localhost:8080/checkout \
  -H 'content-type: application/json' \
  -d '{"order_id":"demo-42","sku":"widget","quantity":1,"amount":42.5}'
```

The expected response contains:

- `status: confirmed`
- An approved payment
- A reserved inventory item

This verifies the basic simulator checkout flow.

### Run Controlled Fault Scenarios

The local Compose setup provides bounded, reversible fault scenarios for payment latency, database-pool exhaustion, and payment regression. Run them with:

```bash
make scenario-latency
make scenario-pool
make scenario-regression
```

Evaluation labels are kept separate from application telemetry. See [Simulator documentation](docs/simulator.md) for control details.

### Running Infrastructure Only

To start only the database, Redis, and observability services:

```bash
make infra-up
```

Stop services with:

```bash
make infra-down
```

Named volumes are retained. To remove local Docker data as well:

```bash
docker-compose down -v
```

### Local Environment Notes

- Compose bind mounts are restricted to `127.0.0.1`.
- If local port `5432` is occupied, set `POSTGRES_HOST_PORT` in `.env` to an available port.
- `.env.example` contains local-only development values. Change passwords before using the environment anywhere beyond a private local machine.

## Local Services

Once the stack is running, the following services are available:

| Service | URL |
|---|---|
| Spur web UI | http://localhost:5173 |
| Backend API | http://localhost:8000 |
| OpenAPI documentation | http://localhost:8000/docs |
| API Gateway | http://localhost:8080 |
| Checkout | http://localhost:8081 |
| Payment | http://localhost:8082 |
| Inventory | http://localhost:8083 |
| Grafana | http://localhost:3000 |
| Prometheus | http://localhost:9090 |
| Loki API | http://localhost:3100 |
| Tempo API | http://localhost:3200 |
| PostgreSQL | localhost:5432 |
| Redis | localhost:6379 |
| OTLP gRPC receiver | localhost:4317 |
| OTLP HTTP receiver | localhost:4318 |

Grafana is provisioned with the overview dashboard and Prometheus, Loki, and Tempo datasources.

The web interface reports backend and simulator health and provides incident creation, correlation, timelines, anomalies, dependencies, and evidence relationships. Backend readiness is available through `/health/ready`.

Grafana's default local admin credentials are provided in `.env.example`.

## Development

Spur provides Make targets for common development and verification workflows.

```bash
make test           # Backend, simulator, and frontend tests
make lint           # Ruff and ESLint
make typecheck      # mypy and TypeScript
make format         # Ruff format

make worker-check   # Enqueue and await Celery ping task
make migrate        # Apply Alembic migrations
make smoke          # Backend readiness and end-to-end simulator check
```

The worker check and migration commands require the stack to be running.

### Host-Based Development

For backend and simulator development outside Docker, install dependencies from each application's directory:

```bash
uv sync --all-groups
```

Use `uv run uvicorn ...` to start the relevant application. Default host URLs target local database, Redis, and OTLP Collector services.

To run the frontend independently:

```bash
cd apps/web
pnpm dev
```

Refer to the [development workflow](docs/development.md) for additional configuration and execution details.

### Next Steps

The current foundation is intended to support further work on:

- Runbook and historical incident retrieval.
- Investigation replay and evaluation of summary quality against isolated scenario ground truth.
- Authentication and tenant boundaries before use beyond a local development environment.

### Scope Boundaries

Spur does not prove root cause or perform automated remediation. AI summaries are read-only and evidence-cited; they may still be incomplete or mistaken. Spur does not include RAG, embeddings-based retrieval, authentication, or tenant isolation. Correlation scores describe evidence relevance, not the probability that one event caused another.

## License

See the repository's license file for licensing information.

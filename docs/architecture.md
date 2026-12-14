# Architecture

## Boundaries

Spur uses a modular monolith for product APIs. `api` owns HTTP concerns, `schemas` defines boundary contracts, `services` is for application use cases, `models` owns persistence models, `database` owns SQLAlchemy infrastructure, and `workers` owns Celery task entry points. The current endpoints are health-only; no incident-analysis logic is present yet.

The simulator is a separate deployable package. The same image runs four role-configured processes; each is independently addressable and communicates over HTTP. This gives us distributed traces and controllable failure boundaries without turning the Spur backend into microservices.

## Runtime

```mermaid
flowchart TD
  UI[React Vite UI] -->|HTTP| API[FastAPI]
  API --> DB[(PostgreSQL pgvector)]
  API --> Broker[(Redis broker and result backend)]
  Worker[Celery worker] --> Broker
  User[Client] --> GW[Gateway]
  GW --> Checkout[Checkout]
  Checkout --> Payment[Payment]
  Checkout --> Inventory[Inventory]
  API -->|OTLP| OTel[OpenTelemetry Collector]
  GW -->|OTLP| OTel
  Checkout -->|OTLP| OTel
  Payment -->|OTLP| OTel
  Inventory -->|OTLP| OTel
  OTel --> Tempo[Tempo traces]
  OTel --> Loki[Loki logs]
  Prom[Prometheus] -->|scrape| API
  Prom -->|scrape| GW
  Prom -->|scrape| Checkout
  Prom -->|scrape| Payment
  Prom -->|scrape| Inventory
  Grafana --> Prom
  Grafana --> Loki
  Grafana --> Tempo
```

## Data and migrations

PostgreSQL is the durable application store and uses the pgvector image; the Compose init script enables the `vector` extension on a fresh database so future retrieval work can share operational ownership. There are no domain tables yet. Alembic is configured, with an intentionally empty initial migration history. Redis is the Celery broker and result backend; it is not the durable incident store.

## Operational choices

- All Compose service ports published to the host bind to loopback.
- Python apps use JSON console logs and export OpenTelemetry log records to the Collector.
- HTTPX instrumentation injects W3C trace context; FastAPI instrumentation creates server spans.
- Metrics are exported from each app's Prometheus reader at its internal port `9464`; Prometheus scrapes those endpoints directly.
- App traces and logs use OTLP/gRPC to the Collector; the Collector exports traces to Tempo OTLP/HTTP and logs to Loki native OTLP/HTTP.
- Compose uses named volumes for database, broker, and observability data. Use `docker compose down -v` only when local state should be deleted.

See [ADRs](decisions) for rationale and [observability](observability.md) for signal details.

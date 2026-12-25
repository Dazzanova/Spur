# Architecture

## System boundaries

Spur keeps its product backend as a FastAPI modular monolith. The API owns HTTP validation and persistence, while focused modules provide telemetry connectors, normalization, correlation strategies, scoring, incident workflows, and database access. Celery runs potentially slow correlation work in a separate worker process; it is not a separate product microservice.

The e-commerce simulator is a separate system under test. One role-configured image runs four independent HTTP services: gateway, checkout, payment, and inventory. Its real network calls provide the service boundaries used for traces and fault simulation.

## Runtime

```mermaid
flowchart TD
  Browser[React UI] -->|incident APIs| API[FastAPI modular monolith]
  API --> DB[(PostgreSQL)]
  API --> Broker[(Redis)]
  Broker --> Worker[Celery correlation worker]
  Worker --> DB
  Worker --> Prom[Prometheus HTTP API]
  Worker --> Loki[Loki HTTP API]
  Worker --> Tempo[Tempo HTTP API]
  Worker --> Deployments[Deployment event records]
  Client[Checkout client] --> Gateway[API Gateway]
  Gateway --> Checkout[Checkout Service]
  Checkout --> Payment[Payment Service]
  Checkout --> Inventory[Inventory Service]
  API -->|OTLP traces and logs| Collector[OpenTelemetry Collector]
  Gateway -->|OTLP| Collector
  Checkout -->|OTLP| Collector
  Payment -->|OTLP| Collector
  Inventory -->|OTLP| Collector
  Collector --> Tempo
  Collector --> Loki
  Prom -->|scrapes app metrics| API
  Prom --> Gateway
  Prom --> Checkout
  Prom --> Payment
  Prom --> Inventory
  Grafana[Grafana] --> Prom
  Grafana --> Loki
  Grafana --> Tempo
```

Prometheus is queried by the worker using its HTTP API; it separately scrapes the applications. Traces and logs go through the OpenTelemetry Collector. Deployment events are stored as application metadata in PostgreSQL; the simulator's deployment-regression control reports its event to a development-only API endpoint.

## Correlation flow

1. A client creates an incident with a timezone-aware, bounded time window and optional service filter.
2. The API stores the incident and queues a Celery correlation run.
3. The worker queries Prometheus, Loki, and Tempo independently and retrieves deployment events from PostgreSQL. A connector failure is recorded as a warning so available sources can still be processed.
4. Source responses are normalized to UTC event, metric-series, and span models. Source identifiers, query references, trace/span IDs, resource attributes, and relevant normalized fields are retained.
5. Metric analysis compares the incident window with a preceding configurable baseline. Trace parent-child data builds observed service dependencies. Temporal and same-service post-deployment strategies create explicit relationships.
6. Evidence metadata, metric anomalies, relationships, and sorted timeline entries are persisted. Raw logs, metrics, and traces remain in their original backends.
7. The UI reads the incident, run status, timeline, anomalies, service dependencies, and relationship explanations from the API.

Correlation is deterministic and reproducible. Candidate generation uses actual trace parent IDs for dependencies, same-service anomaly/symptom windows for temporal edges, and service-indexed deployment windows. It does not produce all-pairs temporal or root-to-descendant trace edges. Equivalent event-pair/type relationships receive a stable SHA-256 key and are deduplicated before selection.

The scorer computes a weighted mean over the components applicable to each relationship type. Default weights are temporal 0.18, trace 0.32, dependency 0.18, anomaly 0.14, deployment 0.08, evidence quality 0.05, and source reliability 0.05. Missing applicable components contribute zero; features outside a relationship type's scope are not part of its denominator. Scores are relevance rankings, not probabilities of causation.

Selection first applies a configurable minimum score, then uses a deterministic weighted top-K with round-robin relationship-type diversity. Defaults retain at most 1,500 relationships, 20 per source evidence, and 500 per relationship type, from no more than 20,000 candidates. `graph_metadata` records candidate, deduplication, threshold, capacity, per-type, and ranking-latency counts. A true `truncated` flag means candidate or capacity limits prevented a complete graph; the UI calls this out. The paginated `GET /api/v1/incidents/{id}/graph` API returns ranked relationships, compact source/target evidence references, and graph metadata. The legacy correlations list endpoint remains available.

## Persistence

PostgreSQL stores incidents, deployment events, evidence metadata and source references, metric anomaly summaries, correlation runs and relationships, and timeline entries. Evidence records avoid copying full telemetry payloads. Alembic manages schema changes. Redis brokers Celery tasks; it is not the durable incident store. The database image includes pgvector for future retrieval work, but this feature does not use embeddings or a vector index.

## Fault and evaluation boundary

Fault controls are available only when explicitly enabled in a development or test environment. The payment service can inject latency or return a deployment-regression failure. The database-pool scenario holds connections from **Spur API's own SQLAlchemy pool**; it is an API/control-plane failure, not a Checkout Service database failure.

Expected scenario labels live under `apps/simulator/evaluation/ground_truth/`. The correlation worker has no dependency on this directory or its contents. A separate evaluator reads labels only after a correlation run and writes an evaluation report. Scenario identifiers and expected causes are not added to operational spans, metrics, or logs.

## Operational choices

- Compose host-published ports bind to loopback by default.
- App traces and logs use OTLP/gRPC to the Collector; Prometheus metrics are exposed on each app's internal port `9464`.
- HTTPX instrumentation propagates W3C trace context between simulator services.
- Connectors validate service names and time windows and cap query volume.
- Named volumes preserve PostgreSQL, Redis, Prometheus, Loki, Tempo, and Grafana state. Use `docker-compose down -v` only when intentionally deleting local data.

See [observability](observability.md), [development](development.md), and the [architecture decision records](decisions/) for details.

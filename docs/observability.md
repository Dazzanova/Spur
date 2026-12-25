# Observability

## Collection pipeline

The backend and four simulator services use the OpenTelemetry Python SDK. FastAPI instrumentation creates server spans; HTTPX instrumentation propagates W3C trace context across service calls. Resources include stable service names and environment attributes. JSON application logs are written to stdout and also exported through the OpenTelemetry logging handler.

Applications send OTLP/gRPC to the Collector at `otel-collector:4317` inside Compose. The Collector exports traces to Tempo OTLP/HTTP and logs to Loki's native OTLP endpoint. App metric readers expose Prometheus-format metrics on internal port `9464`; Prometheus scrapes the backend and each simulator process every 15 seconds. The Celery worker exports candidate, retained, pruning, and ranking-duration measurements through OTLP metrics; the Collector's Prometheus exporter exposes them for scraping. Grafana provisions Prometheus, Loki, and Tempo datasources and an overview dashboard.

The payment process exports its application-level `spur_payment_request_duration_seconds` histogram without fault/scenario labels. Checkout exports its own `spur_simulator_database_pool_*` metrics for capacity, checked-out connections, waiting requests, acquisition duration, and operation outcomes. Spur API keeps its separate `spur_database_pool_*` pool metrics. Labels remain operational dimensions such as job and HTTP route; scenario names and expected causes are not telemetry attributes.

Loki uses local filesystem storage with schema v13/TSDB and structured metadata enabled. Tempo receives OTLP and persists local trace blocks and WAL. Prometheus, Loki, Tempo, and Grafana use named Compose volumes.

## Correlation connectors

The Celery correlation worker queries the existing observability backends directly. It does not replace them or copy raw telemetry into PostgreSQL.

- **Prometheus:** The connector uses fixed `MetricQuery` templates for request rate, latency p50/p95/p99, error rate, Spur API pool utilization, and Checkout pool utilization. Payment percentiles come from the payment authorization histogram; other services use the OpenTelemetry HTTP histogram. Histogram quantiles use cumulative bucket rates over `CORRELATION_HISTOGRAM_RATE_SECONDS` (120 seconds by default) to accommodate the 15-second scrape interval. Service names are allow-listed and arbitrary PromQL is not accepted. Range queries include the configurable pre-incident baseline (15 minutes by default) and incident window.
- **Loki:** The connector queries bounded time windows using the `service_name` label and preserves the log timestamp, labels, trace/span IDs where available, parsed structured fields, and the query reference. It can additionally constrain searches to a validated trace ID or error expression.
- **Tempo:** The connector searches for traces by service and time range, then fetches trace details by trace ID. Parent span IDs provide direct parent-child edges; cross-service parent-child spans are used for observed service dependencies. Same-trace membership indicates request association, not a direct dependency.
- **Deployment events:** The simulator's deployment-regression control reports version-change metadata to a development/test-only API endpoint. PostgreSQL stores these small records, which are normalized alongside source-backend telemetry. Later CI/CD integrations can implement the same event contract.

Each normalized item retains its source, original timestamp, ingestion timestamp where available, service/environment identity, resource attributes, trace identifiers, source reference, and normalized attributes. A correlation run stores evidence metadata and references to Prometheus/Loki/Tempo, not complete raw payloads. If one connector fails, the run records the error and continues with available signals; a run with connector errors is marked `partial`.

## Correlation interpretation

Metric analysis compares current and baseline medians using median absolute deviation plus configured relative and absolute thresholds. Zero latency observations are excluded as no-traffic histogram artifacts. The detector requires configured minimum baseline/current samples, and correlation metadata distinguishes detected anomalies, healthy observations, insufficient samples, missing series, and connector failures. It records percentile, windows, sample counts, query reference, and severity. Trace-derived relationships use observed trace IDs and parent-span IDs. Temporal candidate selection prioritizes failed spans, then slow spans and error logs, before applying its per-anomaly cap. It does not pair every observation in the same time window. A log links to its exact span when possible, otherwise to one trace anchor. Deployment edges include same-service operational evidence and trace-derived callers in a bounded post-deployment window. Deployment association does not prove causality.

The deterministic weighted score is a relevance rank, not a causal probability. Default weights are temporal `0.18`, trace `0.32`, dependency `0.18`, anomaly `0.14`, deployment `0.08`, evidence quality `0.05`, and source reliability `0.05`. Each relationship type declares applicable dimensions; missing applicable dimensions contribute zero, while irrelevant dimensions are excluded. Stored component scores and explanations show the observed signals and scoring inputs.

Candidates receive stable relationship keys and are deduplicated before selection. Selection applies `CORRELATION_MIN_RELATIONSHIP_SCORE` and round-robins relationship types while ranking strongest evidence first, subject to `CORRELATION_MAX_RELATIONSHIPS`, `CORRELATION_MAX_RELATIONSHIPS_PER_SOURCE`, and `CORRELATION_MAX_RELATIONSHIPS_PER_TYPE`. `graph_metadata` records candidate, duplicate, threshold, capacity, and per-type counts and whether the retained graph was truncated. The graph API returns stable pages sorted by score and relationship key.

Ground-truth scenario labels are stored separately under `apps/simulator/evaluation/ground_truth/`. The correlation API and worker do not read those files. The evaluator replays candidate generation from retrieved evidence and reports evidence-check coverage, candidate-generation recall, deduplicated candidate recall, ranking before and after pruning, Precision@K, Recall@K, MRR, nDCG@K, per-type stages, deduplication, truncation, and latency. A low final Recall@K can therefore be separated into evidence retrieval, candidate filtering, and ranking/pruning effects. The service/request-path precision field is a heuristic and is not root-cause accuracy.

## Verify locally

1. Start the stack and send checkout traffic through `http://localhost:8080/checkout`.
2. In Prometheus (`http://localhost:9090`), check **Status → Targets** for `spur-api` and all four `simulator-*` jobs; query `up` and the HTTP duration histogram.
3. In Grafana (`http://localhost:3000`), open **Explore → Tempo** and search recent traces by service. A gateway trace should include checkout and its payment/inventory calls.
4. In Grafana Explore, select Loki and query `{service_name="simulator-gateway"}`. Native Loki OTLP ingestion maps resource `service.name` to the `service_name` label.
5. Run `GET /api/v1/services/dependencies` or create an incident and start correlation to exercise the connectors through the backend.
6. Open the **Spur Overview** dashboard to inspect target health.

Fresh metric anomalies need sufficient baseline observations before the incident and current observations during it. Because Prometheus scrapes every 15 seconds, run normal workload for several scrape intervals before injecting faults. OTLP exports are asynchronous; allow time for new traces and logs to reach their stores.

This stack is for local development, not hardened production use: there is no telemetry authentication/TLS, storage is single-node, and Compose uses local-only credentials. Connector query bounds and timeouts are designed for this development feature, not a multi-tenant production workload.

## References

Configuration follows the official [OpenTelemetry Collector configuration](https://opentelemetry.io/docs/collector/configuration/), [Loki OTLP ingestion](https://grafana.com/docs/loki/latest/send-data/otel/), [Prometheus configuration](https://prometheus.io/docs/prometheus/latest/configuration/configuration/), and [Tempo HTTP API](https://grafana.com/docs/tempo/latest/api_docs/). Image versions are pinned in Compose; validate configuration against those versions during upgrades.

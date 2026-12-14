# Observability

## Signal path

The backend and each simulator service use the OpenTelemetry Python SDK. FastAPI instrumentation creates server spans, and HTTPX instrumentation propagates W3C trace context across internal calls. Resources include a stable `service.name`; simulator services also use the `spur-simulator` namespace. Standard Python logging emits JSON to stdout and an OpenTelemetry logging handler exports log records.

Apps send OTLP/gRPC to the Collector at `otel-collector:4317` inside Compose. Collector pipelines:

- traces → OTLP/HTTP → Tempo (`tempo:4318`)
- logs → OTLP/HTTP native ingestion → Loki (`loki:3100/otlp`)
- metrics received as OTLP → Prometheus exporter (reserved for OTLP metric sources)

Python metric SDKs expose Prometheus format on internal port `9464`. Prometheus scrapes backend and all simulator targets every 15 seconds, persisting to a named volume. Payment processing adds request count by HTTP status and a duration histogram, without fault/scenario labels. The backend exposes pool capacity, checked-out connections, and overflow gauges; those values are operational signals and contain no scenario identifiers. Collector configuration is in `infrastructure/otel/collector.yaml`; metrics targets are in `infrastructure/prometheus/prometheus.yml`.

Loki has local filesystem storage, schema v13/TSDB and structured metadata enabled. Tempo receives OTLP and persists local trace blocks and WAL. Grafana provisions Prometheus, Loki, Tempo and a small scrape-target overview dashboard at startup.

## Verify locally

1. Start the stack and send a checkout request (see the root README).
2. In Prometheus (`http://localhost:9090`), check **Status → Targets** for `spur-api` and all four `simulator-*` jobs. Query `up`.
3. In Grafana (`http://localhost:3000`), open **Explore → Tempo** and search for recent traces by service name; the gateway trace should include checkout and its payment/inventory calls.
4. In Grafana Explore, select Loki and query `{service_name="simulator-gateway"}` or use the service label selector autocomplete. Native Loki OTLP ingestion maps resource `service.name` to its normalized label.
5. Open the **Spur Overview** dashboard for target status.

Signal export is best-effort while the Collector is unavailable; apps continue to serve but log exporter retry/drop behavior will be visible in app logs. This is a local developer stack, not a hardened production deployment (no auth/TLS on internal telemetry, single-node local storage, local-only development credentials).

## References

Configuration follows the official [OpenTelemetry Collector configuration](https://opentelemetry.io/docs/collector/configuration/), [Loki OTLP ingestion](https://grafana.com/docs/loki/latest/send-data/otel/), and [Prometheus configuration](https://prometheus.io/docs/prometheus/latest/configuration/configuration/) documentation. Image versions are pinned in Compose; validate config against those pinned images during upgrades.

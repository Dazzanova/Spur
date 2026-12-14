# ADR 0002: OpenTelemetry with existing observability backends

- Status: Accepted
- Date: 2026-12-15

## Context

The product must correlate logs, metrics, and traces without replacing an organization's observability tools. A common instrumentation and transport layer avoids binding application code to one backend.

## Decision

Instrument Python services with OpenTelemetry. Send traces and logs via OTLP to a Collector, which exports traces to Tempo and logs to Loki. Expose Prometheus-compatible application metrics for Prometheus scraping. Grafana is the local exploration UI.

## Consequences

Service code has a vendor-neutral telemetry interface, while backend-specific configuration remains in infrastructure. Scrape-based metrics are independently operable. Collector or local backend configuration can evolve without changing application request behavior. Local setup is intentionally single-node and not production-hardened.

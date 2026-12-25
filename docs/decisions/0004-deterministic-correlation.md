# ADR 0004: Deterministic correlation over source telemetry

- Status: Accepted
- Date: 2026-12-15

## Context

Incident evidence is distributed across Prometheus, Loki, Tempo, and deployment records. The initial correlation layer must be explainable and repeatable without introducing a second telemetry store, graph database, or LLM.

## Decision

Run correlation in the existing FastAPI modular backend, using Celery for asynchronous execution. Query the existing backends through bounded, independently failing connectors; normalize their responses; and persist incident evidence metadata, source references, anomalies, relationships, and timelines in PostgreSQL. Use metric baseline comparisons, observed trace parent-child relationships, temporal windows, and post-deployment associations as separate strategies.

Relationship strength is a deterministic weighted mean over available evidence components. The score represents relevance, not probability of causation. The default component weights and calculation are documented in `docs/observability.md`.

## Consequences

The original backends remain authoritative for raw telemetry, while PostgreSQL supports incident workflows and reproducible evidence relationships. Missing connector data can result in a partial run rather than losing successful evidence from other sources. Statistical findings depend on adequate observations and are not emitted when configured minimum sample counts are unavailable. Future strategies can be added without moving the backend into a microservice architecture.

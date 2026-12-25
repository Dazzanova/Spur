# ADR 0006: Bound and rank evidence relationships

## Status

Accepted

## Context

The initial relationship generator created broad temporal and same-trace pairs, and stored up to 5,000 relationships without explaining whether the graph was complete. This made the investigation view noisy and did not distinguish candidate volume from retained evidence.

## Decision

Generate temporal edges only between compatible same-service metric anomalies and nearby error logs or failed/slow spans. Generate service dependencies only from real trace parent-child IDs. Anchor a log to its exact span, or at most one trace root, instead of connecting every log to every span. Associate deployments with relevant same-service evidence and services that are callers in observed trace topology.

Give each directed relationship a stable hash key, deduplicate before ranking, apply a configurable score threshold and deterministic diverse top-K limits, and persist graph-selection metadata on the correlation run. Keep evidence references compact in the API and provide a new paginated graph endpoint; retain the original list endpoint for compatibility. Rank by the weighted relevance score, with a deterministic relationship-class tie-break (cross-service dependency, deployment association, anomaly-to-symptom temporal relation, then internal span or trace links). The score includes a configurable `relationship_context` component (default weight `0.12`; service dependency/deployment association `1.0`, temporal `0.85`, anomaly co-occurrence `0.6`, parent-child span `0.4`, same-trace `0.3`) so cross-signal/anomaly evidence can outrank otherwise high-confidence but low-context internal spans. Trace and deployment scores also incorporate observed impact: HTTP 5xx spans score as strong impact, and spans at least 250 ms receive a bounded duration score. Pool saturation requires at least half of the in-window observations to reach the configured utilization threshold; the evidence retains mean, peak and threshold-hit count.

Use evaluator-only relevance labels for scenario ranking metrics. Operational connectors and workers do not load scenario labels. Relevance scores describe evidence ranking and are not causal probabilities.

## Consequences

- Relationship generation is bounded by connector limits, a candidate cap, and per-anomaly symptom caps rather than unconstrained pairwise comparisons.
- Strong direct trace edges are easier to find; temporal and deployment relationships remain supporting evidence.
- Graph truncation and pruning are visible and reproducible.
- Evaluation can report Precision@K, Recall@K, MRR, nDCG@K, and per-type results without presenting a service-path heuristic as verified root-cause accuracy.
- The stored graph is intentionally a ranked working set, not a complete graph when capacity metadata indicates truncation.

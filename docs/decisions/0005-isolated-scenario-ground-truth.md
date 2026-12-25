# ADR 0005: Keep scenario ground truth outside operational evidence

- Status: Accepted
- Date: 2026-12-15

## Context

Controlled fault scenarios provide known expected outcomes so correlation quality can be evaluated. If the correlation worker sees those labels, a benchmark can appear successful without the engine finding the evidence independently.

## Decision

Keep expected affected services and scenario evaluation rules in the simulator's separate ground-truth directory. Do not include this directory in simulator/backend runtime images, application logs, ordinary telemetry, or correlation API responses. The correlation worker only queries operational signals and deployment records. A separate evaluator may read ground truth after a run to calculate a reproducible report.

## Consequences

Scenario results can be compared against known expectations without turning those expectations into investigation evidence. The evaluator is a benchmark tool, not part of the incident workflow; its output must not be presented as proof of root cause. New scenarios must maintain the same separation between observed telemetry and hidden expected labels.

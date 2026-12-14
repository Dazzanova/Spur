# ADR 0001: Modular monolith for Spur's backend

- Status: Accepted
- Date: 2026-12-15

## Context

Spur needs clear boundaries for API, persistence, investigation workflows, and background work. Splitting the product backend into network services before those boundaries and operational needs are known adds deployment and debugging overhead.

## Decision

Keep the Spur backend as one FastAPI application organized by modules. Use a separate Celery worker process for asynchronous tasks, and keep the e-commerce simulator as an independent system under test.

## Consequences

Modules can evolve behind explicit interfaces without introducing internal network hops. API and worker share code and data access. The simulator still supplies real distributed HTTP boundaries for telemetry and investigations. A later split requires evidence of independent scaling or ownership needs.

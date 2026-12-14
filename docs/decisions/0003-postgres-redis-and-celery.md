# ADR 0003: PostgreSQL for application data; Redis and Celery for work

- Status: Accepted
- Date: 2026-12-15

## Context

Spur needs relational persistence and asynchronous job execution. The initial scope does not justify introducing a separate vector service or a complex event platform.

## Decision

Use PostgreSQL 16 with pgvector available through the selected image. Use Redis as Celery broker/result backend. Keep application data authoritative in PostgreSQL; use the extension only when semantic retrieval becomes a defined milestone.

## Consequences

The initial infrastructure has a small operational footprint and can support relational plus future vector data. Redis is not the durable incident record. Migrations are managed by Alembic and the first domain schema remains intentionally empty.

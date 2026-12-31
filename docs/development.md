# Development workflow

## Prerequisites

- Docker Engine and Docker Compose (`docker compose` plugin or `docker-compose` CLI)
- Python 3.12 or later and [`uv`](https://docs.astral.sh/uv/)
- Node.js 22+ and pnpm
- `make` (recommended)

The checked-in `uv.lock` files and `pnpm-lock.yaml` are used for reproducible dependency installation.

## Start the local stack

```bash
cp .env.example .env
make install
make dev
```

`make install` installs the backend, simulator, and frontend dependencies. `make dev` builds the app images and starts the full Compose stack. Host-published service ports bind to `127.0.0.1` by default. Allow time for PostgreSQL and Redis health checks and for the application services to start.

Use `make infra-up` to start only PostgreSQL, Redis, the Collector, Prometheus, Loki, Tempo, and Grafana. `make infra-down` stops Compose services while preserving named volumes. `docker-compose down -v` also deletes local data.

If image builds fail because the Docker builder cannot resolve package hosts, verify registry/PyPI access from the Docker build environment. On systems where host DNS works but builder DNS does not, build the existing images with host networking, for example:

```bash
docker build --network=host -t spur-backend:local -f infrastructure/docker/backend.Dockerfile .
docker build --network=host -t spur-simulator:local -f infrastructure/docker/simulator.Dockerfile .
docker-compose up -d --no-deps backend worker gateway checkout payment inventory
```

This is a build-network workaround; it does not change runtime networking.

## Verify and iterate

```bash
make test
make lint
make typecheck
make format
make worker-check  # requires Redis and the worker
make migrate       # requires PostgreSQL and the backend container
make smoke         # requires the application stack
```

For a focused Python check, run `uv run pytest`, `uv run ruff check src tests migrations`, or `uv run mypy src` from `apps/backend`; use `apps/simulator` for simulator checks. For the web app, run `pnpm test`, `pnpm lint`, `pnpm typecheck`, and `pnpm build` from `apps/web`.

For source changes, rebuild the corresponding image before checking runtime behavior. Use `docker-compose logs <service>` and `docker-compose ps` to inspect startup state.

## Exercise a simulator fault

Run bounded, reversible scenarios with `make scenario-latency`, `make scenario-pool`, or `make scenario-regression`. By default, the runner sends normal traffic for 60 seconds, then uses 20 fault samples spaced two seconds apart so counter changes can be observed across Prometheus scrapes. It records request samples and activation/deactivation times in the ignored `apps/simulator/evaluation/runs/` directory. Reduce `--warmup-seconds` or `--samples` for a quick functional check, but short runs may not produce enough metric observations for anomaly detection. Do not give these runner artifacts or the separate ground-truth file to an investigation system.

To evaluate a scenario against live telemetry, create an incident window covering the recorded fault interval, run correlation, wait for its status to become `completed` or `partial`, and then evaluate it:

```bash
make eval-correlation \
  EVAL_SCENARIO=payment_latency \
  INCIDENT_ID=<incident-uuid> \
  RUN_ID=<correlation-run-uuid> \
  EVAL_K=10
```

The evaluator is a separate benchmark utility. It reads `apps/simulator/evaluation/ground_truth/scenarios.json` only after the correlation run and writes a JSON report under the ignored evaluation-runs directory. It reports Precision@K, Recall@K, MRR, nDCG@K, evidence coverage, duplicate rate, truncation, and per-relationship-type ranking. Its evidence/service-path precision is a relevance heuristic, not verified root-cause accuracy. When no evidence pair matches an independent relevance label, Recall@K and nDCG@K are reported as not applicable. The worker and API do not read those labels.

## Use the incident API

The OpenAPI UI at `http://localhost:8000/docs` describes the available routes. A typical workflow is:

1. `POST /api/v1/incidents` with a title, environment, optional service filter, and timezone-aware `starts_at`/`ends_at` timestamps. Keep the interval within `CORRELATION_MAX_RANGE_HOURS`. Use `service_name: null` to inspect all supported services.
2. `POST /api/v1/incidents/{incident_id}/correlate` to queue a run. The API returns `202 Accepted` with a run ID.
3. Poll `GET /api/v1/incidents/{incident_id}/runs/{run_id}` until its status is `completed`, `partial`, or `failed`.
4. Read `GET /api/v1/incidents/{incident_id}/timeline?run_id=...` and `/evidence`. Use `GET /api/v1/incidents/{incident_id}/graph?run_id=...&limit=50&offset=0` for ranked relationships, compact source/target evidence references, and graph capacity metadata. Filter with `relationship_type`, `service_name`, and `min_score`; page using `limit` and `offset`. The legacy `/correlations?run_id=...` list endpoint remains available. Connector errors on a partial run indicate which sources were unavailable or incomplete.
5. Optionally request a read-only AI summary with `POST /api/v1/incidents/{incident_id}/investigation-summary` and JSON body `{"run_id":"<correlation-run-uuid>"}`. Only completed or partial runs with evidence are eligible.

The service topology endpoint is `GET /api/v1/services/dependencies`; pass timezone-aware `start` and `end` parameters to constrain the Tempo query. Set `refresh=true` to bypass its in-memory cache.

### AI investigation summaries

The summary endpoint is disabled by default and only available when `ENVIRONMENT` is `development` or `test`. To enable it locally, add these values to the untracked `.env` file; never commit a real API key:

```dotenv
AI_INVESTIGATION_ENABLED=true
OPENAI_API_KEY=your-key
OPENAI_MODEL=gpt-4o-mini
```

The backend sends incident metadata, at most 40 timeline entries, and the 30 highest-ranked relationships (with their referenced evidence) to OpenAI. It redacts common secret-like strings, but telemetry can contain personal or sensitive data; review and minimize telemetry before enabling this feature. The browser never receives the API key. Keep the feature disabled on shared or production deployments until authentication, authorization, and rate limiting are in place. Generated summaries are not proof of causation.

Relationship selection defaults are `CORRELATION_MIN_RELATIONSHIP_SCORE=0.35`, `CORRELATION_MAX_RELATIONSHIPS=1500`, `CORRELATION_MAX_RELATIONSHIPS_PER_SOURCE=20`, `CORRELATION_MAX_RELATIONSHIPS_PER_TYPE=500`, and `CORRELATION_MAX_CANDIDATES=20000`. The worker stores the actual candidate, deduplication, threshold, capacity, and per-type counts in `graph_metadata`. A truncated result is a ranked working set, not a complete graph.

## Database changes

Create a migration from `apps/backend` with `uv run alembic revision --autogenerate -m "describe change"`. Review generated SQL and indexes rather than treating autogeneration as a schema review. Apply checked-in migrations with `make migrate` while the Compose backend and PostgreSQL are running.

## Troubleshooting

- Check `docker-compose ps` and `docker-compose logs <service>` for service health and startup errors.
- The local API readiness endpoint checks PostgreSQL and Redis: `GET /health/ready`.
- OTLP export is asynchronous. Allow a short delay before searching for fresh logs or traces.
- Correlation requires a baseline preceding the incident window. For meaningful metric anomalies, generate normal traffic long enough for several Prometheus scrapes before injecting a fault.
- A `partial` correlation run can still contain useful evidence; inspect its `connector_errors` before drawing conclusions.
- Local credentials in `.env.example` are for private development only. Do not use them in a shared or production deployment.

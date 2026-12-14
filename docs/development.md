# Development workflow

## Requirements

Docker Compose, Python 3.12+, `uv`, Node 22+, pnpm, and Make. The checked lockfiles are used for reproducible installs.

## First run

```bash
cp .env.example .env
make install
make dev
```

`make dev` builds the three app images and starts the complete local stack. It runs the web app in Vite development mode and the Python apps from their image environments. Host-published ports bind to `127.0.0.1` only. Set `TELEMETRY_ENABLED=false` in test environments to avoid exporting test logs/spans to a local Collector.

## Iteration

For Python dependency or source changes, run `uv sync --all-groups` in the relevant app directory and regenerate that app's `uv.lock` with `uv lock` when dependencies change. Rebuild the corresponding service with `docker compose up --build <service>` to verify container behavior.

For the frontend, run `cd apps/web && pnpm install` when dependencies change, then `pnpm dev`, `pnpm test`, `pnpm lint`, `pnpm typecheck`, and `pnpm build` as needed. Commit the updated `pnpm-lock.yaml` alongside dependency changes.

Common operations:

```bash
make test
make lint
make typecheck
make format
make infra-up
make infra-down
make worker-check  # requires the worker and Redis to be running
make migrate       # requires PostgreSQL to be running
```

Host-based Python servers may use local defaults, but the default OTLP endpoint assumes a Collector on `localhost:4317`. Compose overrides endpoints and database URLs to use service DNS.

## Database changes

Create migrations from `apps/backend` using `uv run alembic revision --autogenerate -m "describe change"` once SQLAlchemy models exist. Review generated migrations; do not rely on autogeneration as a substitute for schema review. `make migrate` applies migrations in the running backend container.

## Troubleshooting

- `docker compose ps` and `docker compose logs <service>` identify startup/health errors.
- `make infra-down` preserves volumes. `docker compose down -v` deletes all local persisted data.
- Check that ports 3000, 3100, 3200, 4317-4318, 5173, 5432, 6379, 8000, 8080-8083, and 9090 are available.
- OTLP exports are asynchronous; allow a short delay before querying a newly generated trace or log.
- Local passwords in `.env.example` are not suitable outside a private development workstation.

# Distributed simulator

The simulator is a deliberately small e-commerce request path, separate from Spur's investigation backend. Compose runs one Python image as four independent processes. Each listens on container port `8080`; host ports map gateway `8080`, checkout `8081`, payment `8082`, and inventory `8083`.

```mermaid
sequenceDiagram
  participant Client
  participant Gateway
  participant Checkout
  participant Payment
  participant Inventory
  participant PostgreSQL
  Client->>Gateway: POST /checkout
  Gateway->>Checkout: POST /checkout
  Checkout->>PostgreSQL: insert checkout record
  par fulfill order
    Checkout->>Payment: POST /charge
  and reserve stock
    Checkout->>Inventory: POST /reserve
  end
  Checkout-->>Gateway: confirmed + results
  Gateway-->>Client: checkout response
```

Send a checkout request through the gateway:

```bash
curl -sS -X POST http://localhost:8080/checkout \
  -H 'content-type: application/json' \
  -d '{"order_id":"order-1","sku":"widget","quantity":1,"amount":19.95}'
```

Gateway forwards the validated Pydantic request to checkout. Checkout concurrently calls payment and inventory. HTTPX has an explicit timeout and propagates trace context. Downstream timeouts/connections return 503; downstream HTTP errors return 502. Each service exposes `/health/live` and `/health/ready`.

## Fault injection

Fault injection is disabled by default in application settings. The local Compose configuration enables it for development. Administrative controls are mounted only when fault injection is enabled in a `development` or `test` environment; do not enable them in production.

Payment controls are available at `http://localhost:8082/admin/faults`:

- `POST` `{"kind":"payment_latency","duration_seconds":30,"latency_ms":1600}` adds deterministic latency to payment requests.
- `POST` `{"kind":"deployment_regression","duration_seconds":30}` makes payment return HTTP 503. The payment service reports a deployment event with old/new version, environment, timestamp, and source to Spur's development-only API. Failure to report this metadata does not disable the injected fault.
- `DELETE` immediately deactivates the active payment fault; `GET` reports its state. Faults expire automatically and reset when the service process stops.

The existing `database_pool_exhaustion` scenario targets **Spur API's own SQLAlchemy database pool**. It is a control-plane fault, not a Checkout Service failure. Its control endpoint is `http://localhost:8000/admin/faults`.

Checkout also uses PostgreSQL through its own bounded SQLAlchemy pool and writes each order to the isolated `simulator_app.checkout_records` schema/table in the existing `spur` database. Pool size, overflow, and acquisition timeout are configurable with `SIMULATOR_DATABASE_POOL_SIZE`, `SIMULATOR_DATABASE_MAX_OVERFLOW`, and `SIMULATOR_DATABASE_POOL_TIMEOUT_SECONDS`. The `checkout_database_pool_exhaustion` scenario reserves real Checkout pool connections through `http://localhost:8081/admin/faults`, produces connection acquisition timeouts during checkout persistence, and releases them explicitly or at TTL expiry. Prometheus metrics use the `spur_simulator_database_pool_*` prefix; Spur API metrics retain the separate `spur_database_pool_*` prefix. Run it with `make scenario-checkout-pool`.

## Run scenarios and correlate evidence

The scenario runner warms the selected service with normal traffic for 60 seconds, activates a fault, sends baseline/injected/recovery requests, records timestamps/status/durations, and releases the fault in a cleanup path. Fault samples are spaced two seconds apart by default so sustained errors span multiple Prometheus scrapes.

```bash
make scenario-latency
make scenario-pool
make scenario-checkout-pool
make scenario-regression
```

Run the reproducible end-to-end benchmark to execute each scenario, create a neutral incident window, correlate live Prometheus/Loki/Tempo evidence, and then apply evaluator-only labels:

```bash
make benchmark-scenarios
```

It writes the fault artifacts and a combined evaluation report under `apps/simulator/evaluation/runs/`. Use `--scenario <name>` or the sampling options on `scripts/benchmark_scenarios.py` for a smaller focused run.

For more samples (recommended because Prometheus scrapes every 15 seconds), run the script directly:

```bash
cd apps/simulator
uv run python ../../scripts/run_scenario.py payment_latency \\
  --samples 20 --sample-interval-seconds 2 --warmup-seconds 60
```

Artifacts are written to the ignored `apps/simulator/evaluation/runs/` directory. Use the recorded activation/deactivation timestamps to create an incident window through `POST /api/v1/incidents`, then queue a correlation with `POST /api/v1/incidents/{incident_id}/correlate`. Use `service_name: null` to collect all supported services, then poll the run endpoint and inspect its evidence, correlations, and timeline. The [development guide](development.md) documents the API workflow and evaluator command.

## Evidence and ground-truth isolation

The correlation worker uses only observable data from Prometheus, Loki, Tempo, and deployment records. It does not read the scenario artifact or expected labels. Expected affected services and evaluation rules are kept separately in `apps/simulator/evaluation/ground_truth/scenarios.json`; this directory is not copied into the simulator image, and labels are not attached to operational logs, spans, or metrics.

`scripts/evaluate_correlation.py` is a separate benchmark tool. It reads ground truth only after a stored correlation run, computes coverage and other reproducible checks, and writes a report under the ignored evaluation-runs directory. Do not include ground truth or scenario artifacts in an investigator's context.

# Distributed simulator

The simulator is a deliberately small e-commerce request path, separate from Spur's backend. Compose runs one Python image as four independent processes. Each listens on container port `8080`; host ports map gateway `8080`, checkout `8081`, payment `8082`, and inventory `8083`.

```mermaid
sequenceDiagram
  participant Client
  participant Gateway
  participant Checkout
  participant Payment
  participant Inventory
  Client->>Gateway: POST /checkout
  Gateway->>Checkout: POST /checkout
  par fulfill order
    Checkout->>Payment: POST /charge
  and reserve stock
    Checkout->>Inventory: POST /reserve
  end
  Checkout-->>Gateway: confirmed + results
  Gateway-->>Client: checkout response
```

Use the gateway with a small JSON order payload:

```bash
curl -sS -X POST http://localhost:8080/checkout \
  -H 'content-type: application/json' \
  -d '{"order_id":"order-1","sku":"widget","quantity":1,"amount":19.95}'
```

Gateway forwards the validated Pydantic request to checkout. Checkout concurrently calls payment and inventory. HTTPX has an explicit timeout (default three seconds) and trace propagation instrumentation. Downstream timeouts/connections return 503; downstream HTTP errors return 502. Each service exposes `/health/live` and `/health/ready`.

## Controlled M1 scenarios

Fault injection is disabled in application settings by default. The local Compose setup opts in for the backend and payment process when `ENVIRONMENT` is `development`; the admin routes are not mounted outside `development`/`test`. Controls bind only through the existing localhost ports. Do not enable this feature in a production deployment.

Payment controls are available at `http://localhost:8082/admin/faults`:

- `POST` with `{"kind":"payment_latency","duration_seconds":30,"latency_ms":1600}` adds deterministic latency to every payment request.
- `POST` with `{"kind":"deployment_regression","duration_seconds":30}` returns HTTP 503 from payment.
- `DELETE` immediately deactivates the current payment fault; `GET` reports its current state. Faults expire automatically and reset when the service process stops.

The API's actual SQLAlchemy pool can be exhausted via `POST http://localhost:8000/admin/faults` with `{"duration_seconds":30}`. `DELETE` on the same endpoint releases it. The generic control path avoids placing the scenario name in access logs or spans. All configured pool slots are held by open connections until explicit release or TTL expiry. Settings `DATABASE_POOL_SIZE`, `DATABASE_MAX_OVERFLOW`, and `DATABASE_POOL_TIMEOUT_SECONDS` control the bounded pool. Pool pressure is observable through `spur_database_pool_capacity`, `spur_database_pool_checked_out`, and `spur_database_pool_overflow` Prometheus gauges; readiness fails while no connection can be acquired.

Run a reproducible sample and save only operational observations (timestamps, status codes, durations) under the ignored `apps/simulator/evaluation/runs/` directory:

```bash
make scenario-latency
make scenario-pool
make scenario-regression
```

Each run includes baseline, injected, and recovery requests, and releases its control in a `finally` path. Evaluation labels and expected causes are kept separately in `apps/simulator/evaluation/ground_truth/scenarios.json`; that directory is not copied into the simulator image and the labels are never attached to logs, spans, or metrics. Scenario artifacts are local and must not be provided to an investigator as ground truth.

# DriftMedic — Public Interactive Lab Backend Contract (Stage 1)

This document describes the Stage 1 backend implementation that powers DriftMedic's controlled, synthetic-data Interactive Lab. It reuses existing Phase 9–14 engines and the Phase 17 stateless patch validator without modifying production databases, external services, or the 1M-row local dataset.

## 1. Security Flags and Boundaries

- `PUBLIC_DEMO_MODE` (default: `false`): blocks every HTTP `POST`, `PUT`, `PATCH`, and `DELETE` request with `403`.
- `PUBLIC_INTERACTIVE_LAB_ENABLED` (default: `false`): must be explicitly enabled **together with** `PUBLIC_DEMO_MODE=true`. Enabling `PUBLIC_INTERACTIVE_LAB_ENABLED=true` while `PUBLIC_DEMO_MODE=false` fails startup with `ConfigurationError`.
- In [render.yaml](../render.yaml), `PUBLIC_DEMO_MODE` is `"true"` and `PUBLIC_INTERACTIVE_LAB_ENABLED` defaults to `"false"`.
- When both flags are `true`, the middleware in [main.py](../backend/app/main.py) exempts **only** these exact methods and normalized paths (trailing slashes, percent-encoded slashes, backslashes, and `..` segments are rejected):
  - `GET /api/v1/demo/scenarios`
  - `POST /api/v1/demo/runs`
  - `GET /api/v1/demo/runs/{run_id}` (`demo_[a-f0-9]{16}`)
  - `POST /api/v1/demo/validate-patch`
- All other mutating endpoints (`/api/v1/incidents`, `/analyze`, `/investigate`, `PUT`, `DELETE`, etc.) continue to return `403`.

### Process-Local Limits

Implemented in [demo_limits.py](../backend/app/core/demo_limits.py):
- **Rate limiter:** sliding-window `20 requests / 60s` per direct client host (`request.client.host`; does **not** blindly trust `X-Forwarded-For`). Process-local only — not distributed across replicas.
- **Concurrency:** bounded semaphore (`max_concurrent_runs = 2`); returns `429` when saturated.
- **Request size caps:** `4 KB` for `/api/v1/demo/runs`, `48 KB` total / `32 KB` SQL for `/api/v1/demo/validate-patch`.
- **Run cache:** thread-safe LRU + TTL in-memory cache (`max_entries = 100`, `ttl_seconds = 3600`). Entries are **ephemeral** — lost on restart or redeployment and are **not** permanent incident records.

## 2. Compact Synthetic Fixture

Implemented in [synthetic_demo.py](../analytics/fault_injection/fixtures/synthetic_demo.py).
- **264 deterministic synthetic rows** matching the 8-column Online Retail II source contract (`data/` is intentionally excluded from Docker images):
  - `240` `VALID_SALE` rows across `120` distinct invoices (2 lines each; 5-digit synthetic StockCodes `91001–91030`; 6-digit synthetic invoices `700000–700119`; ~20% expected NULL `Customer ID`).
  - `12` `CANCELLATION_RETURN` rows (`C`-prefix invoices, negative quantity, positive price).
  - `8` `INVENTORY_ADJUSTMENT` rows (non-`C` invoices, negative quantity, zero price).
  - `4` `NON_MERCHANDISE_FEE` rows (`StockCode="POST"`).
- Contains **zero** private customer information and **zero** copied UCI rows.
- Sample size exceeds `MIN_DISTRIBUTION_SAMPLE_SIZE = 100` so Phase 12 monitors `M1`, `M2`, `M3`, and `M5` execute mathematically.

## 3. Supported Allowlisted Scenarios

Derived from `CatalogueManager` over `analytics/config/fault_scenarios.yaml` with **zero ground-truth exposure** in public responses or detector inputs:

| Scenario ID | Type | Description | Real Engines Exercised |
|---|---|---|---|
| `F01` | `FAULT` | Missing expected daily source batch (KPIs stay `NULL`, never fabricated `0`) | Phase 11 DQ (`DQ_G8_EXPECTED_BATCH_PRESENT`), Phase 13, Phase 14 |
| `F06` | `FAULT` | Unexpected NULL `Customer ID` regression (`60` populated rows) | Phase 11 DQ (`DQ_G1_CUSTOMER_ID_COMPLETENESS_REGRESSION`), Phase 12 (`M5`), Phase 13, Phase 14 |
| `F08` | `FAULT` | `10x` unit-price scale corruption (`120` `VALID_SALE` rows) | Phase 11 DQ (`DQ_G5_UNIT_PRICE_SOURCE_MATCH`), Phase 12 (`M1`, `M3`), Phase 13, Phase 14 |
| `F10` | `FAULT` | SQL join fan-out (`100` duplicated `VALID_SALE` rows) | Phase 11 DQ (`DQ_G8_NO_JOIN_FANOUT`), Phase 12 (`M1`), Phase 13, Phase 14 |
| `F13` | `FAULT` | Write-off precedence regression via `classify_record(..., invert_writeoff_precedence=True)` (zero dbt SQL modified) | Phase 11 DQ (`DQ_G7_WRITEOFF_PRECEDENCE`), Phase 13, Phase 14 |
| `C02` | `CONTROL` | Legitimate cancellations and inventory adjustments control | Phase 11 DQ (`PASS`), Phase 12 (`NORMAL`), Phase 14 (`CLEAN`) |

Deferred/unsupported checks are explicitly reported in every run result:
- `M4_WEEKDAY_ROBUST_KPI`: `INSUFFICIENT_DATA` (single synthetic trading day; requires `>= 10` prior matching weekdays).
- `GROUP_9_SIMULATED_FRESHNESS`: `DEFERRED` (no ingestion arrival SLA metadata in synthetic fixture).

## 4. Stateless Patch Validation

`POST /api/v1/demo/validate-patch` accepts `{ "relative_path", "proposed_content" }` and **never** trusts caller-supplied `original_content`. It loads the authoritative original SQL from the allowlisted `analytics/dbt/models/*.sql` file, runs `validate_candidate_patch(..., allow_masking_warnings=False)` (SQLGlot AST parsing, DML/DDL/destructive blocking, empty-SQL rejection, `WHERE FALSE` / `COALESCE(..., 0)` masking detection), and returns a diff, SHA-256 patch hash, risk level, and explicit `sql_executed: false` / `filesystem_modified: false` guarantees.

## 5. Local Testing

```powershell
$env:APP_ENV="development"
$env:PUBLIC_DEMO_MODE="true"
$env:PUBLIC_INTERACTIVE_LAB_ENABLED="true"
uvicorn backend.app.main:app --reload
```

Automated verification:

```powershell
python -m pytest backend/tests/test_interactive_lab.py backend/tests/test_config.py backend/tests/test_public_demo_mode.py backend/tests/test_backend_api.py tests/test_engineering_regressions.py -v
```

## 6. Remaining Disabled / Mocked Integrations

- Live Neon branch creation/deletion (`BRANCH_VERIFICATION_LIVE_ENABLED = False`).
- Live GitHub draft PR creation (`GITHUB_PR_LIVE_ENABLED = False`).
- Live Gemini API investigation calls and Langfuse tracing.
- Live OIDC/RBAC login middleware for FastAPI/MCP routes.
- Core Incident tables are **never** written by public Interactive Lab runs.

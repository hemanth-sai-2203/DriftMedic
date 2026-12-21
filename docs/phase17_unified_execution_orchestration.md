# DriftMedic — Phase 17: Unified Execution Orchestration (Offline Mocked)

## 1. Scope & Authorization Disclosure

Phase 17 connects Phases 12–16 into a single deterministic, fail-closed, auditable orchestration workflow using **mocked adapters only**.

- **All live execution flags remain `False`:**
  - `ACTION_EXECUTION_ENABLED = False`
  - `SANDBOX_LIVE_EXECUTION_ENABLED = False`
  - `SANDBOX_LIVE_READONLY_ENABLED = False`
  - `NEON_BRANCH_PROVISIONING_ENABLED = False`
  - `POSTGRES_LIVE_CONNECTION_ENABLED = False`
  - `DBT_LIVE_INVOCATION_ENABLED = False`
- **Mocked vs. Live:** Neon branch provisioning, PostgreSQL connections, dbt command invocations, and OIDC tokens are **mocked**. No live infrastructure, real credentials, or external identity providers are accessed.
- **Phase 18 (real Neon child-branch smoke test) is NOT authorized and NOT implemented.**

## 2. Modules (`analytics/execution/`)

| Module | Role |
|---|---|
| `run_models.py` | Typed run models, `ExecutionRunStatus`, `ALLOWED_RUN_TRANSITIONS`, and 6 fail-closed feature flags. |
| `query_catalogue.py` | Fixed, reviewed, parameterized read-only SQL templates mapped to `M1`–`M5` and paired with allowlisted dbt selectors. |
| `readiness.py` | Preflight gate checking flags, Phase 15 bundle checksums, plan status/TTL, OIDC JWTs, SoD, query catalogue, and dbt static read-only safety. |
| `orchestrator.py` | `UnifiedExecutionOrchestrator` coordinating Phases 12–16 with idempotency, explicit transitions, safe mock cleanup, failure preservation, and signed audit closure. |
| `cli.py` | Offline inspection CLI: `preflight`, `list-runs`, `show-run`, `verify-run`, `compare-runs`, `validate-audit`. |

## 3. Hardened Phase 16 Security Controls

- **OIDC (`auth.py`):** Validates JWK `kty`/`use`/`alg`, enforces `nbf` + `exp` + bounded clock skew, and binds SoD to `(issuer, subject)` identity keys.
- **Signed Audit Log (`audit_log.py`):** Adds monotonic `seq`, `key_id`, and rotation keyring support; explicitly discloses that HMAC proves integrity under a shared key (not individual-user non-repudiation) and that local JSONL is not immutable remote storage.
- **Neon Client (`neon_client.py`):** Blocks pooled endpoints (`-pooler`), bounds TTL (`1–24h`), tracks `seen_run_ids`, and records `audit_events` for branch lifecycle operations.
- **PostgreSQL Adapter (`postgres_adapter.py`):** Enforces `sslmode=verify-full`, `lock_timeout`, `pg_roles` privilege checks, and blocks dangerous functions (e.g., `pg_sleep`, `dblink`, `lo_import`).
- **dbt Adapter (`dbt_adapter.py`):** Appends `--no-store-failures` on `test` and provides `inspect_project_read_only()` static hook/macro verification.

## 4. Known Limitations

- Successful read-only verification sets `anomaly_corrected = False` and never claims the underlying anomaly was resolved.
- External OIDC IdP, FastAPI integration, least-privilege DB role provisioning, and live Neon branch smoke testing remain deferred to Phase 18+.

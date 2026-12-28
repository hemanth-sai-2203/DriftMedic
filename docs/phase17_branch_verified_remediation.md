# DriftMedic — Official Phase 17: Complete Branch-Verified Remediation Workflow

## 1. Two Operating Modes (Strict Separation)

- **Mode A — Public Portfolio Demo (`PUBLIC_DEMO_MODE=true`)**:
  - Allows browsing incidents, running the 6 allowlisted synthetic Interactive Lab scenarios (when `PUBLIC_INTERACTIVE_LAB_ENABLED=true`), inspecting lineage/RCA, and stateless SQL patch validation (`/api/v1/demo/validate-patch`).
  - **Blocks** every Phase 17 private remediation endpoint with HTTP `403`. `REMEDIATION_PRIVATE_API_ENABLED=true` combined with `PUBLIC_DEMO_MODE=true` fails startup with `ConfigurationError`.
  - [render.yaml](../render.yaml) keeps all live remediation flags disabled.

- **Mode B — Private Authenticated Staging (`PUBLIC_DEMO_MODE=false`, `REMEDIATION_PRIVATE_API_ENABLED=true`, `OIDC_AUTH_ENABLED=true`)**:
  - Requires verified RS256 OIDC Bearer JWTs, least-privilege RBAC permissions, and authenticated separation of duties (`proposer != approver`).
  - Persists proposals, verification runs, approvals, GitHub draft PR handoffs, and SHA-256 hash-chained audit events in PostgreSQL (or disposable SQLite for offline tests).

`UnifiedExecutionOrchestrator` (`analytics/execution/orchestrator.py`) remains a separate mocked read-only execution/audit orchestrator and is not merged into Phase 17.

---

## 2. Lifecycle & State Machine

```text
PROPOSED
  → VALIDATED (or VALIDATION_FAILED)
  → BRANCH_VERIFICATION_RUNNING
  → AWAITING_APPROVAL (VERIFIED / VERIFIED_WITH_WARNINGS + branch deleted)
    | VERIFICATION_FAILED (regression, error, masking, inconclusive)
    | CLEANUP_FAILED (branch delete failed; blocks approval & handoff)
  → APPROVED (independent approver, exact patch_hash match, clean branch teardown)
    | REJECTED (forbidden after PR_CREATED)
  → PR_CREATED (draft PR only, never auto-merged)
    | HANDOFF_FAILED (base moved, GitHub API error, invalid branch)
```

Updating candidate SQL via `PATCH /api/v1/remediation/proposals/{id}` (pre-handoff) computes a new `patch_hash` and resets status to `PROPOSED`, invalidating all prior verification runs and approvals.

---

## 3. Database Schema & Migration (`0003_branch_remediation`)

Implemented in [remediation.py](../backend/app/models/remediation.py) and [0003_branch_remediation.py](../backend/alembic/versions/0003_branch_remediation.py) (`down_revision = "0002_incident_investigations"`):

- `remediation_proposals` — FK to `incidents.id`, unique nullable `idempotency_key`, `proposer_identity`, `target_repository`, `base_branch`, `base_commit`, `target_file_path`, `original_content_hash`, `proposed_content_hash`, `patch_hash`, `unified_diff`, `status`, `risk_level`, warnings/errors/destructive findings.
- `verification_runs` — FK to `remediation_proposals.id`, unique `(proposal_id, idempotency_key)`, `parent_branch_id`, `child_branch_id`, `patch_hash`, `verdict`, `before_metrics_json`, `after_metrics_json`, `dq_comparison_json`, `sql_dbt_results_json`, `diagnostics_json`, `branch_cleaned_up`, `cleanup_status`, `cleanup_error`, `live_mode`.
- `approval_records` — FK to `remediation_proposals.id` & `verification_runs.id`, unique `(proposal_id, verification_run_id, approver_identity, decision)`, `patch_hash`, `approver_identity`, `decision`, `reason`.
- `github_handoffs` — FK to `remediation_proposals.id` & `verification_runs.id`, unique `proposal_id` and `idempotency_key` (prevents duplicate PRs), `approved_patch_hash`, `repository`, `source_branch`, `target_branch`, `pr_number`, `pr_url`, `draft`, `status`, `error_message`.
- `remediation_audit_events` — Append-only, per-proposal monotonic `seq` + `prev_event_sha256` / `event_sha256` chain.

> **Audit Disclosure:** `remediation_audit_events` provides application-level **tamper-evident, SHA-256 hash-chained audit history**. It is **not** immutable WORM storage; true immutability requires infrastructure-level append-only sinks.

---

## 4. Private API Route & Permission Matrix (`/api/v1/remediation`)

Every route requires `PUBLIC_DEMO_MODE=false`, `REMEDIATION_PRIVATE_API_ENABLED=true`, and a valid RS256 Bearer JWT. Caller-supplied `proposer_id`, `approver_id`, `original_content`, and `roles` are rejected (`extra="forbid"`).

| Method & Path | Permission | Notes |
|---|---|---|
| `GET /proposals` | `remediation:read` | Pagination + `incident_id`/`status` filters |
| `POST /proposals` | `remediation:propose` | Loads original SQL from Git at `base_commit`; idempotent |
| `GET /proposals/{id}` | `remediation:read` | Returns persisted proposal record |
| `PATCH /proposals/{id}` | `remediation:propose` | Updates candidate SQL; recomputes `patch_hash` & resets to `PROPOSED` |
| `POST /proposals/{id}/validate` | `remediation:validate` | Authoritative SQLGlot AST, destructive SQL, & masking check |
| `POST /proposals/{id}/verify` | `remediation:verify` | Disposable Neon child branch verification + guaranteed cleanup; idempotent |
| `GET /proposals/{id}/verification` | `remediation:read` | Latest verification run details |
| `POST /proposals/{id}/approve` | `remediation:approve` | Row-locked (`FOR UPDATE` on PG); SoD + exact `patch_hash` + clean branch required |
| `POST /proposals/{id}/reject` | `remediation:reject` | SoD enforced; blocked after `PR_CREATED` |
| `POST /proposals/{id}/handoff` | `remediation:handoff` | Draft PR only; checks approval, hash, cleanup, base SHA; idempotent |
| `GET /proposals/{id}/audit` | `remediation:read` | Ordered hash-chained audit events |

---

## 5. Adapters & Boundary Protections

- **OIDC / JWKS (`analytics/execution/auth.py`, `backend/app/core/auth.py`)**: RS256 allowlist, exact `iss`/`aud`/`sub`/`exp`/`nbf` validation, bounded clock skew, thread-safe JWKS cache with rate-limited refresh on unknown `kid`.
- **RBAC (`analytics/security/rbac.py`)**: Least-privilege mapping across `viewer`, `analyst`, `engineer`, `approver`, and `admin`.
- **Neon REST v2 Transport (`analytics/execution/neon_client.py`)**: `NeonHttpxTransport` with Bearer auth, HTTPS requirement, unpooled URI guard, `production` parent rejection, `sbx_` prefix, and guaranteed cleanup recording (`CLEANUP_FAILED` blocks approval/handoff).
- **Isolated dbt Execution & Workload Executor (`analytics/branch_remediation/verifier.py`, `analytics/branch_remediation/workload_executor.py`)**:
  - `prepare_isolated_dbt_workspace` copies `analytics/dbt` to disposable temp storage (rejecting traversal and non-allowlisted paths); `run_allowlisted_dbt_command` uses `shell=False`, allowlisted subcommands (`compile`, `run`, `test`), explicit timeout handling (`subprocess.TimeoutExpired` / `OSError`), and log redaction.
  - `PostgresDbtWorkloadExecutor` validates the disposable Neon child branch, retrieves an unpooled URI in memory, runs a read-only PostgreSQL connectivity probe (`default_postgres_probe` via `psycopg`: `SELECT current_database(), current_user`, rejecting forbidden databases), writes a credential-free `profiles.yml` referencing `env_var(...)` only, builds a least-privilege child-process env (excluding unrelated secrets like `NEON_API_KEY` and `GITHUB_TOKEN`), runs `compile` + `test` before the patch and `compile` + `run` + `test` after the patch, parses failing node IDs from `target/run_results.json`, and scrubs credentials from all output.
  - Bound into `RemediationService` via `_default_workload_executor(settings, file_loader=...)`. Fails closed with `RemediationPolicyError` whenever `BRANCH_VERIFICATION_LIVE_ENABLED` is `False` (no mock/dummy executor bound as default, no global mutable state).
- **GitHub REST v3 Transport (`analytics/branch_remediation/github_handoff.py`)**: `GitHubHttpxTransport` verifies base commit ref, creates a dedicated branch ref (never protected, never force-pushed), commits only allowlisted changed files, and opens a **draft** PR (never auto-merged).
- **`/metrics` (`backend/app/api/routes.py`)**: Disabled by default in `APP_ENV=production` unless `METRICS_AUTH_TOKEN` is set (constant-time `hmac.compare_digest` Bearer check).
- **MCP Server (`analytics/investigation/cli.py`)**: Refuses non-loopback bind unless `MCP_ALLOW_NON_LOOPBACK=true` because the installed MCP SDK lacks built-in OIDC middleware.

---

## 6. Feature Flags (All Live Flags Default to `False`)

- `OIDC_AUTH_ENABLED=false`
- `REMEDIATION_PRIVATE_API_ENABLED=false`
- `BRANCH_VERIFICATION_LIVE_ENABLED=false`
- `GITHUB_PR_LIVE_ENABLED=false`
- `METRICS_ENABLED` (`true` in dev; `false` in production unless `METRICS_AUTH_TOKEN` set)
- Required private target env vars when live flags are enabled: `OIDC_ISSUER`, `OIDC_AUDIENCE`, `OIDC_JWKS_URL`, `REMEDIATION_TARGET_REPOSITORY`, `REMEDIATION_BASE_BRANCH`, `REMEDIATION_APPROVED_BASE_COMMIT`, `NEON_PROJECT_ID`, `NEON_APPROVED_PARENT_BRANCH_ID`, `NEON_API_KEY`, `GITHUB_TOKEN`.
- Optional workload executor env vars: `DBT_EXECUTABLE` (default `"dbt"`), `DBT_VERIFY_SELECTORS` (default `"stg_online_retail_ii,stg_online_retail_ii__source_audit"`), `DBT_VERIFY_TIMEOUT_SECONDS` (default `120`), `NEON_VERIFICATION_ROLE_NAME` (optional).

---

## 7. Honest Verification Status

- **Implemented & Offline-Tested (Mock Adapters / Generated RSA Keys / Stubbed Subprocess):**
  - OIDC/JWKS caching & rotation, RBAC, SoD, SQLAlchemy models, Alembic migration `0003_branch_remediation` (disposable SQLite cycle), proposal/validation/verification/approval/rejection/handoff/audit APIs (`backend/tests/test_phase17_remediation_api.py`, 8 tests).
  - `PostgresDbtWorkloadExecutor` & `_default_workload_executor` fail-closed binding: successful before/after execution, dbt compilation failure, PostgreSQL probe failure with secret redaction, command timeout handling, missing-executor fail-closed API behavior, branch cleanup on success and failure, `CLEANUP_FAILED` blocking approval and handoff, and URI/selector/env-redaction guards (`backend/tests/test_phase17_workload_executor.py`, 8 tests).
  - `NeonHttpxTransport` and `GitHubHttpxTransport` (mocked via `httpx.MockTransport`), isolated dbt workspace helpers, `/metrics` protection, and MCP loopback guard.
- **Implemented, Bound in Staging Runtime, NOT Live-Tested:**
  - Real Neon disposable child-branch API calls against a dedicated staging branch.
  - Real `psycopg` connectivity probe and real `dbt` subprocess execution inside a staging worker image (**note:** `dbt-core` / `dbt-postgres` must be installed in the staging worker image — not currently in `backend/requirements.txt` or `backend/Dockerfile`).
  - Real GitHub draft PR creation against a staging repository.
  - Real external IdP JWKS/JWT exchange.

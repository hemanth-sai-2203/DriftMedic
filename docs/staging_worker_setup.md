# DriftMedic — Private Staging Worker Configuration (Phase 17)

This guide defines the configuration contract for running `PostgresDbtWorkloadExecutor` inside a **dedicated private staging worker** built from [Dockerfile.staging-worker](../backend/Dockerfile.staging-worker).

> **Keep public deployments isolated:** Never install `dbt-core` / `dbt-postgres` in the public Render demo image ([backend/Dockerfile](../backend/Dockerfile)), and never set any live remediation flag to `true` in `render.yaml`.

---

## 1. Image Build & Verification (No Credentials Required)

```bash
docker build -f backend/Dockerfile.staging-worker -t driftmedic-staging-worker:local .
docker run --rm driftmedic-staging-worker:local dbt --version
```

The build pins `dbt-core==1.9.11` and `dbt-postgres==1.9.1` (matching the validated Phase 6–8 Neon `dev` environment) alongside `backend/requirements.txt` (including `psycopg[binary]==3.3.10`).

*Note:* Docker CLI is unavailable on the local Windows workstation, so image build verification runs in GitHub Actions `containers` job or on a private Linux staging host.

---

## 2. Required Private Staging Environment Variables

All live flags remain **`false` by default** and fail closed at startup unless every required companion variable is set:

| Variable | Default | Purpose |
|---|---|---|
| `PUBLIC_DEMO_MODE` | `false` | Must be `false` in private Mode B staging (enforced by `ConfigurationError`). |
| `OIDC_AUTH_ENABLED` | `false` | Must be `true` when `REMEDIATION_PRIVATE_API_ENABLED=true`. |
| `OIDC_ISSUER` / `OIDC_AUDIENCE` / `OIDC_JWKS_URL` | `""` | External IdP RS256 verification settings. |
| `REMEDIATION_PRIVATE_API_ENABLED` | `false` | Enables `/api/v1/remediation/*` routes behind OIDC + RBAC. |
| `BRANCH_VERIFICATION_LIVE_ENABLED` | `false` | Enables `_default_workload_executor` (`PostgresDbtWorkloadExecutor`) and live Neon child-branch API calls. |
| `GITHUB_PR_LIVE_ENABLED` | `false` | Enables `GitHubHttpxTransport` draft PR handoff. |
| `NEON_PROJECT_ID` | `""` | Must match approved project ID (`solitary-sound-80302801` or dedicated staging project). |
| `NEON_APPROVED_PARENT_BRANCH_ID` | `""` | Approved non-production parent branch (`dev` only; `production` is rejected in code). |
| `NEON_API_KEY` | `""` | Scoped Neon branch-management API key (**never** reuse previously exposed credentials). |
| `NEON_DATABASE_NAME` | `driftmedic_dev` | Target database on disposable child branch (`production`/`prod`/`postgres` rejected). |
| `NEON_VERIFICATION_ROLE_NAME` | `""` | Dedicated staging verification role (optional; passed to unpooled `connection_uri` lookup). |
| `DBT_EXECUTABLE` | `dbt` | Path to `dbt` binary inside the worker container. |
| `DBT_VERIFY_SELECTORS` | `stg_online_retail_ii,stg_online_retail_ii__source_audit` | Comma-separated explicit dbt selectors (shell characters & wildcards rejected; zero-match runs fail closed). |
| `DBT_VERIFY_TIMEOUT_SECONDS` | `120` | Per-command subprocess timeout (`shell=False`). |
| `GITHUB_TOKEN` | `""` | Fine-grained PAT scoped only to target staging repository branches/draft PRs. |

---

## 3. Execution & Cleanup Guarantees

1. **Before patch:** Creates a disposable `sbx_<run_id>` child branch from `dev`, validates target metadata, checks connectivity with read-only `default_postgres_probe`, writes a credential-free `profiles.yml` referencing `env_var(...)` only, builds a least-privilege child env (no `NEON_API_KEY` / `GITHUB_TOKEN`), and runs `dbt compile` + `dbt test`.
2. **After patch:** Applies only allowlisted SQL changes inside an isolated temp workspace and runs `dbt compile` + `dbt run` + `dbt test`.
3. **Cleanup:** Always attempts `DELETE` of the verified disposable child branch in `finally`. Any delete failure marks the proposal `CLEANUP_FAILED`, which blocks both approval (`409`) and GitHub draft PR handoff.
4. **Honest status:** Currently **implemented and offline-tested** with mocked HTTP transports and stubbed subprocesses. Real Neon branch provisioning, real `psycopg` probe, real `dbt` execution, real OIDC IdP exchange, and real GitHub draft PR creation have **not** been live-tested yet.

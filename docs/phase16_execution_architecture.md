# DriftMedic — Phase 16 (Stages 16.1–16.3): Offline Mocked Execution Architecture

## 1. Authorization Boundary

Stages 16.1–16.3 are implemented strictly **offline with mocked transports, connections, and keys**.

- `ACTION_EXECUTION_ENABLED = False` (unchanged).
- `SANDBOX_LIVE_EXECUTION_ENABLED = False` (unchanged).
- **Stage 16.4 (live disposable Neon child-branch smoke test) is NOT approved and NOT implemented.**
- No real Neon API requests, PostgreSQL connections, dbt invocations, external IdP calls, or database writes occur.

## 2. Modules (`analytics/execution/`)

| Stage | Module | Responsibility |
|---|---|---|
| 16.1 | `auth.py` | Provider-agnostic RS256 OIDC JWT verifier (`OIDCVerifier`, JWKS), `AuthenticatedPrincipal`, and authenticated `authorize_sod()` rejecting invalid signatures, expiry, wrong `iss`/`aud`, unauthorized roles, and all self-approval combinations. |
| 16.1 | `audit_log.py` | Append-only JSONL `SignedAuditLog` combining SHA-256 hash chaining (drift/reordering detection) with HMAC-SHA256 signatures (authenticated tamper detection using a protected key). |
| 16.2 | `neon_client.py` | `NeonBranchClient` with injected `NeonHTTPTransport`, restricting creation to disposable `sbx_<run_id>` children of `dev` (`br-muddy-flower-bi2kleeb`), blocking `production`/`dev`/default branches, and refusing deletion of uncertain branches. |
| 16.3 | `postgres_adapter.py` | `ReadOnlyPostgresAdapter` enforcing `SET TRANSACTION READ ONLY`, `statement_timeout`, active database/role verification, least-privilege roles, DML/DDL rejection, and `redact_secrets()`. |
| 16.3 | `dbt_adapter.py` | `DbtReadOnlyAdapter` enforcing explicit `ALLOWED_DBT_SUBCOMMANDS` (`test`, `compile`), `ALLOWED_DBT_SELECTORS`, `shell=False`, and rejecting wildcards, graph operators, bare `dbt run`, and `production`/`dev` targets. |

## 3. Limitations

- External OIDC provider selection and FastAPI integration are deferred.
- Real Neon branch API keys and least-privilege PostgreSQL read-only credentials are not provisioned or accessed.
- All five remediation actions (`M1`–`M5`) remain strictly read-only (`M3` = `Decimal` price-scale/precision audit only).
- Production execution and Stage 16.4 live testing remain out of scope pending explicit future authorization.

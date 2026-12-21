# DriftMedic — Deferred Enhancements Backlog (Future Versions)

The following capabilities are **explicitly deferred** beyond the Phase 18 offline initial release. They must **not** be implemented or enabled without separate review and explicit authorization.

## 1. Deferred Enhancements

1. **External OIDC Provider Selection, Deployment & Identity Lifecycle**
   - Select and integrate a real IdP (e.g., GitHub, Google, Microsoft Entra, Keycloak) with live JWKS fetching, key rotation, revocation, and real user/service identity lifecycle management.
   - Replaces offline mocked RS256 test tokens in `analytics/execution/auth.py`.

2. **FastAPI Authentication & Backend Service Deployment**
   - Build and deploy the `backend/` FastAPI service hosting authenticated approval, triage, and orchestration endpoints (and connecting `frontend/`).

3. **External Key Management, Rotation & Remote Immutable Audit Storage**
   - Provision KMS/vault-managed keys, automated key rotation, per-user asymmetric signing (non-repudiation), and a remote WORM/immutable append-only audit sink replacing local `SignedAuditLog` JSONL files.

4. **Live Neon Disposable Child-Branch Provisioning & Cleanup**
   - Implement a live HTTP transport for `NeonBranchClient` with scoped `NEON_SANDBOX_API_KEY`, real branch TTL enforcement, orphan-branch reconciliation, and verified deletion safeguards (creating exclusively from `dev` `br-muddy-flower-bi2kleeb`).

5. **Real PostgreSQL Read-Only Connections & Live Database Pilots**
   - Provision a dedicated least-privilege `sandbox_ro` PostgreSQL role with `sslmode=verify-full`, run an opt-in read-only smoke test against one disposable child branch, and verify zero impact on `dev` or `production`.

6. **Live dbt Execution & Package/Hook Side-Effect Review**
   - Configure a `sandbox` dbt target, audit any future dbt packages/macros/hooks/materializations for write side effects, and execute allowlisted read-only `dbt test --no-store-failures` / `dbt compile` in isolated branches.

7. **Data-Changing Remediation (DML, DDL, Price Corrections, Production Writes)**
   - Corrective `M3` unit-price rescaling, SQL/dbt patch application, isolated-branch mutation verification, GitHub PR publication, and any production modification.

8. **Operational Deployment, Monitoring, Credential Rotation & Incident Recovery**
   - Containerization (`infrastructure/`), CI/CD, observability (Langfuse/metrics/alerts), credential rotation schedules, backup/recovery runbooks, and on-call incident handling.

## 2. Preserved Safety Restrictions

Until explicitly superseded in a future authorized phase:
- Never target `production` (`br-icy-shape-birw1my5`) or protected `dev` (`br-muddy-flower-bi2kleeb`) for execution.
- Keep all six live-execution flags set to `False`.
- Do not retrieve, expose, log, or invent real credentials.
- Do not perform external network calls, live database access, real dbt execution, or data mutations.
- Always preserve failure evidence and existing audit history.

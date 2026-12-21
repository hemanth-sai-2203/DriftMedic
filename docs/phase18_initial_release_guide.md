# DriftMedic — Phase 18: Initial Release Guide (Offline / Mock-Based)

> **Release Scope Disclosure:** This initial release is **strictly offline and mock-based**. All six live-execution flags are hard-disabled (`False`). Live Neon branching, live PostgreSQL connections, live dbt execution, external OIDC authentication, and data-changing remediation are **not** enabled and are **not** claimed as production-ready.

## 1. Architecture & Phase Flow

```text
Phase 12 (anomaly_detection)   -> JSON/MD evaluation report (backtest is stdout-only)
  -> Phase 13 (root_cause)     -> JSON/MD lineage & non-speculative explanation report
  -> Phase 14 (remediation)    -> Risk-assessed, human-approved, dry-run plan (JSON/MD)
  -> Phase 15 (sandbox)        -> SHA-256 artifact bundle + offline read-only fixture audit
  -> Phase 16 (execution.*)    -> Mocked OIDC, signed audit log, Neon/PG/dbt safety adapters
  -> Phase 17 (orchestrator)   -> Unified offline mocked orchestration + manifest + CLI
```

## 2. Environment & Dependency Requirements

- **Python:** `3.12.2` (global env includes `pytest`, `PyYAML`, `cryptography`, `psycopg2`, `fastapi`, `authlib`, `httpx`, `sqlalchemy`, `alembic`, `pydantic`).
- **dbt environment (optional/offline static inspection):** `analytics/dbt/.venv` pins `dbt-core==1.9.11`, `dbt-postgres==1.9.1`, `PyYAML==6.0.5`, `psycopg2-binary==2.9.13`.
- **No external services, credentials, Docker, or GPU are required** for the offline initial release.
- Raw dataset and Phase 3 extracts live under gitignored `data/raw/` and `data/processed/raw/online_retail_ii/`.

## 3. Repository Overview (Active Modules)

| Path | Purpose |
|---|---|
| `analytics/anomaly_detection/` | Phase 12 statistical/ML monitors (`M1`–`M5`), calibration, backtest, CLI |
| `analytics/root_cause/` | Phase 13 lineage graphs, deterministic explainers, CLI |
| `analytics/remediation/` | Phase 14 remediation catalogue, risk engine, approval workflow, dry-run, CLI |
| `analytics/sandbox/` | Phase 15 artifact bundles, local policy/SoD, Option A offline fixture adapter, CLI |
| `analytics/execution/` | Phase 16/17 mocked OIDC, signed audit log, Neon/PG/dbt adapters, query catalogue, readiness, orchestrator, CLI |
| `analytics/config/` | Canonical `fault_scenarios.yaml` and `stockcode_classification.yaml` |
| `analytics/dbt/` | dbt staging, intermediate, mart models, seeds, and invariant SQL tests |
| `docs/` | Contracts, validation reports, handover, deferred backlog, and phase guides |
| `tests/` | Offline unit, integration, regression, security, and release smoke tests |

## 4. Offline CLI Commands (Verified via `--help`)

```powershell
# Phase 12 — Statistical anomaly detection (backtest is stdout-only)
python -m analytics.anomaly_detection.cli backtest
python -m analytics.anomaly_detection.cli evaluate-baseline --evaluation-id eval_demo
python -m analytics.anomaly_detection.cli validate eval_demo

# Phase 13 — Root-cause analysis & lineage
python -m analytics.root_cause.cli analyze-report data/processed/anomaly_evaluations/eval_demo.json --investigation-id rca_demo
python -m analytics.root_cause.cli lineage M3_UNIT_PRICE_DISTRIBUTION unit_price_psi
python -m analytics.root_cause.cli validate rca_demo

# Phase 14 — Remediation plan, approval, dry-run (offline only)
python -m analytics.remediation.cli recommend data/processed/root_cause_reports/rca_demo.json --plan-id plan_demo
python -m analytics.remediation.cli list
python -m analytics.remediation.cli show plan_demo
python -m analytics.remediation.cli validate plan_demo
# transition / approve / reject / dry-run operate on explicit recommendation_id

# Phase 15 — Artifact bundle & offline fixture sandbox
python -m analytics.sandbox.cli create-bundle --evaluation <p12.json> --investigation <p13.json> --plan <p14.json>
python -m analytics.sandbox.cli verify-bundle <bundle.json>
python -m analytics.sandbox.cli check-readiness <bundle.json> <recommendation_id> --executor-id executor_1
python -m analytics.sandbox.cli run-offline <bundle.json> <recommendation_id> --executor-id executor_1 --cleanup

# Phase 17 — Execution flag preflight & run/audit inspection
python -m analytics.execution.cli preflight
python -m analytics.execution.cli list-runs
python -m analytics.execution.cli show-run <run_id>
python -m analytics.execution.cli verify-run <run_id>
python -m analytics.execution.cli compare-runs <run_1> <run_2>
python -m analytics.execution.cli validate-audit <audit.jsonl>
```

> **Note on `validate-audit`:** Requires environment variable `DRIFTMEDIC_AUDIT_HMAC_KEY` (or `--hmac-key-env`) matching the key used to sign that test audit log.

## 5. Interpreting Readiness Failures & Restrictions

- `live execution flag(s) must remain False` — safety block preventing activation of deferred live adapters.
- `Bundle verification failed` / `Checksum mismatch` — upstream Phase 12/13/14 JSON changed after bundling; rebuild and re-approve the bundle.
- `Identity/SoD verification failed` — invalid/expired JWT, wrong `iss`/`aud`, unauthorized role, or reused `(issuer, subject)` across submitter/approver/executor.
- `approval window expired` — plan age exceeds TTL (`max_plan_age_hours`).

## 6. Reproducible Verification Procedure & Release Checklist

1. **Flags disabled:** Verify all 6 flags are `False` via `python -m analytics.execution.cli preflight`.
2. **Catalogue valid:** `python analytics/validate_fault_scenarios.py` → `VALID`, `19` scenarios (`14` fault, `5` control), `9/9` DQ groups.
3. **Static compile:** `python -m compileall -q analytics/anomaly_detection analytics/root_cause analytics/remediation analytics/sandbox analytics/execution`.
4. **Tests:** Run focused Phase 18 smoke test (`pytest -v tests/test_release_smoke.py`) and the full Phases 12–17 regression suite (`79` tests).
5. **Backtest unchanged:** `python -m analytics.anomaly_detection.cli backtest` matches `137` days, `959` checks, `65` anomalies, `0.0678`, fingerprint `e5892c00fed3c3e22c274aa05cbc35096e368e2ce28cef984815fe5dde96ced1`.
6. **Phase 3 checksums unchanged:** Workbook + both `.jsonl.gz` sheet SHA-256 hashes match `data/processed/raw/online_retail_ii/manifest.json`.
7. **Deferred items documented:** See [deferred_enhancements.md](deferred_enhancements.md).
8. **Handover accurate:** See [project_handover_phases_12_to_17.md](project_handover_phases_12_to_17.md).

## 7. Known Limitations

- All Phase 16/17 external integrations (OIDC, Neon, PostgreSQL, dbt) are mocked offline.
- Local CLI identities in Phases 14–15 are self-reported (not authenticated).
- SHA-256 bundle checksums detect drift/stale inputs, not authenticated tampering.
- Shared-key HMAC audit logs do not provide individual-user non-repudiation or remote WORM immutability.
- Repository currently has uncommitted/untracked files (`git status` shows initial project files awaiting an owner-approved commit).

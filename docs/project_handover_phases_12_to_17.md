# DriftMedic — Project Handover (Phases 12–17)

**Status:** Phases 12–17 are implemented and verified **offline**. Live database execution, external authentication deployment, and data-changing remediation are **disabled** and deferred to later versions.

## 1. Verified Baseline Snapshot

| Check | Verified Value |
|---|---|
| Combined Phases 12–17 test suite (19 modules) | **79 collected, 79 passed, 0 failed, 0 skipped, 0 errored** (`283.21s`, exit `0`) |
| Historical Phase 12 backtest | `137` comparable days, `959` KPI checks, `65` anomalies, `kpi_flag_rate = 0.0678`, `36` flagged days (`day_flag_rate = 0.2628`), `0` insufficient-data observations |
| Dataset fingerprint | `e5892c00fed3c3e22c274aa05cbc35096e368e2ce28cef984815fe5dde96ced1` |
| Phase 3 raw workbook SHA-256 (`data/raw/online_retail_II.xlsx`) | `bcbe73b35f5b7babf197fb0cb983a11f5d9ff929078d4aa53d171b1f2df2e980` |
| Phase 3 extract 1 SHA-256 (`year_2009_2010.jsonl.gz`) | `b9072846dd527e116a8f83e8eb5d07fe1366b3b5ca6af274ca2381f8aecd9220` |
| Phase 3 extract 2 SHA-256 (`year_2010_2011.jsonl.gz`) | `b1cea801cb3c77ec28800a3465e4f7e6359cebd7a7a65ee6fe17fa13ce8fd174` |
| Fault-scenario catalogue (`validate_fault_scenarios.py`) | `VALID` — `19` scenarios (`14` fault, `5` control), `9/9` DQ groups covered |
| All 6 live-execution flags | All `False` (see Section 3) |

## 2. Completed Phases (12–17)

### Phase 12 — Statistical and ML Anomaly Detection
- **Purpose:** Explainable, deterministic statistical anomaly detection across five monitor families (`M1` invoice revenue distribution, `M2` quantity distribution, `M3` unit-price distribution, `M4` weekday-aware robust daily KPIs, `M5` Customer ID NULL-rate proportion).
- **Key Modules:** `analytics/anomaly_detection/` (`models.py`, `baselines.py`, `detectors.py`, `calibration.py`, `evaluator.py`, `reports.py`, `cli.py`).
- **Interfaces / Dependencies:** Consumes Phase 3 extracts and Phase 10 fault/control run artifacts; writes deterministic JSON/Markdown to `data/processed/anomaly_evaluations/` (`backtest` is stdout-only).
- **Tests:** 18 tests across `test_anomaly_models.py`, `test_anomaly_baselines.py`, `test_anomaly_detectors.py`, `test_anomaly_calibration.py`, `test_anomaly_integration.py` (all passed).
- **Limitations & Boundaries:** Clean-archive flag rates reflect genuine retail volatility/seasonality; statistical anomalies do not prove root cause. Offline only.

### Phase 13 — Anomaly Root-Cause Analysis and Data Lineage
- **Purpose:** Non-speculative, evidence-backed explanations and verified column/model lineage (`source → extraction → transformation → KPI → monitor → anomaly → explanation`) with explicit `FindingCertainty` classification.
- **Key Modules:** `analytics/root_cause/` (`models.py`, `lineage.py`, `explainer.py`, `analyzer.py`, `reports.py`, `cli.py`).
- **Interfaces / Dependencies:** Consumes Phase 12 evaluation JSON reports; writes deterministic JSON/Markdown to `data/processed/root_cause_reports/`.
- **Tests:** 13 tests across `test_root_cause_lineage.py`, `test_root_cause_explainer.py`, `test_root_cause_integration.py` (all passed).
- **Limitations & Boundaries:** External ERP pricing feed and retail promo calendar are explicitly marked `UNAVAILABLE`. Zero causal speculation without evidence.

### Phase 14 — Controlled Remediation and Action Management
- **Purpose:** Safe recommendation catalogue (`M1`–`M5`), conservative risk scoring (`auto_approval_allowed = False`), human-in-the-loop approval state machine, transition audit trail, and offline dry-run validation.
- **Key Modules:** `analytics/remediation/` (`models.py`, `catalogue.py`, `risk.py`, `recommender.py`, `workflow.py`, `dry_run.py`, `reports.py`, `cli.py`).
- **Interfaces / Dependencies:** Consumes Phase 13 investigation reports; writes deterministic JSON/Markdown to `data/processed/remediation_plans/`.
- **Tests:** 12 tests across `test_remediation_catalogue.py`, `test_remediation_workflow.py`, `test_remediation_integration.py` (all passed).
- **Limitations & Boundaries:** `ACTION_EXECUTION_ENABLED = False`. Local CLI identity strings are self-reported, not real authentication. Dry runs never modify data (`data_modified = False`).

### Phase 15 — Offline Fixture Sandbox
- **Purpose:** Pluggable `SandboxAdapter` contract with Option A (Offline Fixture Sandbox) only, unified SHA-256 artifact bundles, local role/TTL/SoD policy checks, and ownership-marked disposable workspaces.
- **Key Modules:** `analytics/sandbox/` (`models.py`, `artifacts.py`, `policy.py`, `adapter.py`, `adapters/offline_fixture.py`, `runner.py`, `cli.py`).
- **Interfaces / Dependencies:** Bundles Phase 12 → 13 → 14 JSON reports; reuses Phase 10 `PROTECTED_PATHS` and `compute_baseline_fingerprint()`.
- **Tests:** 14 tests across `test_sandbox_artifacts.py`, `test_sandbox_policy.py`, `test_sandbox_offline_runner.py` (all passed).
- **Limitations & Boundaries:** `SANDBOX_LIVE_EXECUTION_ENABLED = False`. SHA-256 checksums detect accidental drift, not authenticated tampering. `M3` executes read-only `Decimal` auditing only (no price correction).

### Phase 16 — Isolated DB Integration and Authenticated Execution Architecture *(Mocked/Offline Only)*
- **Purpose:** Provider-agnostic RS256 OIDC verification, HMAC-SHA256 + SHA-256 hash-chained audit logging, Neon disposable child-branch lifecycle guards, read-only PostgreSQL adapter, and allowlisted read-only dbt adapter.
- **Key Modules:** `analytics/execution/` (`auth.py`, `audit_log.py`, `neon_client.py`, `postgres_adapter.py`, `dbt_adapter.py`).
- **Hardening Verified:** JWK `use`/`alg`, `nbf`, `(issuer, subject)` identity binding, monotonic `seq` + `key_id` rotation keyring, pooled-endpoint rejection, `sslmode="verify-full"`, `lock_timeout`, `pg_roles` privilege checks, `--no-store-failures`, and `inspect_project_read_only()` confirming 0 hooks/`store_failures`/`run_query` in `analytics/dbt/`.
- **Tests:** 13 tests across `test_execution_auth.py`, `test_execution_audit_log.py`, `test_neon_branch_client.py`, `test_execution_adapters.py` (all passed).
- **Limitations & Boundaries:** **Mocked/offline only.** No live Neon API calls, PostgreSQL connections, dbt invocations, or external IdP integration were approved or verified. HMAC proves shared-key integrity, not per-user non-repudiation; local JSONL is not immutable remote storage.

### Phase 17 — Unified Execution Orchestration *(Mocked/Offline Only)*
- **Purpose:** End-to-end deterministic orchestration connecting Phases 12–16 with typed run models, reviewed parameterized read-only SQL query catalogue (`M1`–`M5`), fail-closed preflight gates, idempotency, audited transitions, mocked adapter execution, failure preservation, and offline CLI.
- **Key Modules:** `analytics/execution/` (`run_models.py`, `query_catalogue.py`, `readiness.py`, `orchestrator.py`, `cli.py`).
- **Tests:** 9 tests in `tests/test_execution_orchestrator.py` (all passed).
- **Limitations & Boundaries:** All 6 live flags remain `False`. Read-only audits always record `data_modified = False` and `anomaly_corrected = False`.

## 3. Verified Live-Execution Flags (`analytics/execution/run_models.py`)

| Flag | Value |
|---|---|
| `ACTION_EXECUTION_ENABLED` | `False` |
| `SANDBOX_LIVE_EXECUTION_ENABLED` | `False` |
| `SANDBOX_LIVE_READONLY_ENABLED` | `False` |
| `NEON_BRANCH_PROVISIONING_ENABLED` | `False` |
| `POSTGRES_LIVE_CONNECTION_ENABLED` | `False` |
| `DBT_LIVE_INVOCATION_ENABLED` | `False` |

## 4. Related Canonical Documentation

- Deferred backlog: [deferred_enhancements.md](deferred_enhancements.md)
- Phase 18 initial release guide: [phase18_initial_release_guide.md](phase18_initial_release_guide.md)
- Phase-specific docs: [statistical_anomaly_detection.md](statistical_anomaly_detection.md), [root_cause_and_lineage.md](root_cause_and_lineage.md), [controlled_remediation.md](controlled_remediation.md), [offline_sandbox_execution.md](offline_sandbox_execution.md), [phase16_execution_architecture.md](phase16_execution_architecture.md), [phase17_unified_execution_orchestration.md](phase17_unified_execution_orchestration.md).

# DriftMedic — Initial Offline Release Manifest

- **Project:** DriftMedic — Branch-Verified Data Pipeline Incident Triage and Remediation Workbench
- **Release Identifier:** `initial-offline-release-candidate` *(no semantic version assigned)*
- **Release Readiness Status:** `READY_FOR_OWNER_REVIEW` *(pending owner approval for initial Git commit and `img1.png` disposition)*
- **Production Readiness:** **NOT production-ready.** Strictly offline / mock-based initial release.

## 1. Phase Coverage

- **Phases 2–11:** Dataset profiling, contract, Phase 3 extraction, PostgreSQL DDL, dbt staging/intermediate/marts, DQ baselines/invariants, fault-scenario catalogue (`F01`–`F14`, `C01`–`C05`), fault injection framework, deterministic DQ engine.
- **Phase 12:** Statistical & ML Anomaly Detection (`analytics/anomaly_detection/`).
- **Phase 13:** Root-Cause Analysis & Data Lineage (`analytics/root_cause/`).
- **Phase 14:** Controlled Remediation & Action Management (`analytics/remediation/`).
- **Phase 15:** Offline Fixture Sandbox (`analytics/sandbox/`).
- **Phase 16:** Isolated DB Integration & Authenticated Execution Architecture *(mocked/offline only)* (`analytics/execution/`).
- **Phase 17:** Unified Execution Orchestration *(mocked/offline only)* (`analytics/execution/`).
- **Phase 18–19:** Initial Release Readiness, Smoke Tests & Baseline Finalization.

## 2. Canonical Documentation Paths

- `README.md`
- `docs/project_handover_phases_12_to_17.md`
- `docs/deferred_enhancements.md`
- `docs/phase18_initial_release_guide.md`
- `docs/initial_release_manifest.md`

## 3. Required Components

- **Source:** `analytics/`, `infrastructure/postgres/001_warehouse_schema.sql`
- **Configuration:** `.gitignore`, `.env.example` (placeholders and safe non-secret defaults only)
- **Tests:** `tests/` (20 consolidated test modules covering Phases 12–18)
- **Excluded (gitignored):** `.env`, `.env.*` (except `.env.example`), `.neon`, `data/raw/*`, `data/processed/*`, `analytics/dbt/.venv/`, `analytics/**/profiles.yml`, `__pycache__/`, `*.pyc`, `target/`, `logs/`
- **Unreferenced asset (pending owner decision):** `img1.png` (`855,594` bytes; excluded from proposed initial commit)

## 4. Fresh Consolidated Verification Results

| Verification | Command / Scope | Exit Code | Result |
|---|---|---:|---|
| Consolidated Phases 12–18 pytest | 20 test modules (`test_anomaly_*`, `test_root_cause_*`, `test_remediation_*`, `test_sandbox_*`, `test_execution_*`, `test_neon_branch_client`, `test_release_smoke`) | `0` | **81 collected, 81 passed, 0 failed, 0 skipped, 0 errored** (`354.44s`) |
| Static compilation | `python -m compileall -q analytics/anomaly_detection analytics/root_cause analytics/remediation analytics/sandbox analytics/execution tests/test_release_smoke.py` | `0` | Clean |
| Fault-scenario catalogue | `python analytics/validate_fault_scenarios.py` | `0` | `VALID` — `19` scenarios (`14` fault, `5` control), `9/9` DQ groups covered |
| Phase 17 preflight & flags | `python -m analytics.execution.cli preflight` | `0` | `preflight_ok: true`, `mocked_only: true`, all 6 flags `false` |
| All 5 phase CLI `--help` | `anomaly_detection`, `root_cause`, `remediation`, `sandbox`, `execution` | `0` | `ALL_5_CLI_HELP_EXIT=0` |
| Historical Phase 12 backtest | `python -m analytics.anomaly_detection.cli backtest` | `0` | `137` comparable days, `959` checks, `65` anomalies, `kpi_flag_rate = 0.0678`, `36` flagged days (`0.2628`), `0` insufficient data, fingerprint `e5892c00fed3c3e22c274aa05cbc35096e368e2ce28cef984815fe5dde96ced1` |
| Phase 3 SHA-256 checksums | Workbook + 2 `.jsonl.gz` sheet extracts vs `manifest.json` | `0` | All 3 exact matches (`raw_match`, `s1_match`, `s2_match` = `true`) |

## 5. Safety Restrictions (All `False`)

- `ACTION_EXECUTION_ENABLED = False`
- `SANDBOX_LIVE_EXECUTION_ENABLED = False`
- `SANDBOX_LIVE_READONLY_ENABLED = False`
- `NEON_BRANCH_PROVISIONING_ENABLED = False`
- `POSTGRES_LIVE_CONNECTION_ENABLED = False`
- `DBT_LIVE_INVOCATION_ENABLED = False`

## 6. Known Limitations

- Phase 16/17 integrations (OIDC, Neon, PostgreSQL, dbt) are mocked offline only.
- External OIDC provider, FastAPI backend, KMS/remote WORM audit storage, live Neon child branches, live PostgreSQL/dbt execution, and data-changing remediation are deferred to future versions (`docs/deferred_enhancements.md`).
- No initial Git commit has been made yet (awaiting owner approval).

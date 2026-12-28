# DriftMedic — Complete Project-Wide Audit Report

**Audit Date:** 2026-12-28  
**Repository:** `https://github.com/hemanth-sai-2203/DriftMedic`  
**Local Branch / HEAD:** `main` at `94008e6 fix: allow X-Correlation-ID header in CORS`  
**Audit Type:** Read-only repository, code, test, integration, and deployment audit (zero source code modified).

---

## 1. Executive Project Status

DriftMedic (*Branch-Verified Data Pipeline Incident Triage & Remediation Workbench*) has a **complete offline engineering foundation** spanning Phases 1–20, plus post-roadmap Stage 1–3 additions (Interactive Lab backend, minimal Next.js workbench frontend, browser acceptance fixes, and persisted Phase 17 private remediation workflow with `PostgresDbtWorkloadExecutor`).

However, **several live external integrations, container runtime dependencies, and repository hygiene items remain unverified or incomplete**. Treating offline/mocked tests as "live complete" would be inaccurate.

### Headline Phase Breakdown (Official 20-Phase Roadmap)

| Status Category | Count | Phases |
|---|---:|---|
| **COMPLETE AND VERIFIED** | **10** | Phases 1, 2, 3, 4, 5, 6, 7, 8, 9, 10 |
| **IMPLEMENTED BUT NOT FULLY VERIFIED** | **8** | Phases 11, 12, 13, 14, 15, 16, 17, 18 |
| **PARTIALLY IMPLEMENTED** | **2** | Phases 19, 20 |
| **NOT IMPLEMENTED** | **0** | — |
| **BLOCKED** | **0** | *(No hard code blocker; live cloud checks await rotated credentials & staging environment)* |
| **NEEDS INVESTIGATION** | **0** | *(Specific operational checks marked inline in Section 3)* |

### Test Suite Reality Check

| Suite | Collected | Latest Verified Execution | Notes |
|---|---:|---|---|
| `backend/tests/` (7 files) | **42** | **42/42 PASSED** (`111.81s`, exit `0`, this session) | Includes `test_phase17_workload_executor.py` (8) and `test_phase17_remediation_api.py` (8). |
| `tests/` (37 files) | **216** | Collected cleanly (`pytest --collect-only`, exit `0`) | **Not re-run as a single batch in this audit**; historical runs passed per-phase suites. |
| dbt tests (`analytics/dbt/tests/`) | **143** (historical) | Staging `73/73`, marts `59/59`, Phase 8 `10/10` (`143` logged PASS on Neon `dev`) | Historical Windows shutdown hang resolved with `--no-send-anonymous-usage-stats`. |
| Frontend (`typecheck` / `build`) | 10 Next.js routes | Previously passed (`tsc --noEmit` & `next build`, exit `0`) | No frontend files changed in recent Phase 17 executor step. |

---

## 2. Complete 20-Phase Status Matrix

| # | Official Phase Name | Status | Evidence & Implemented | Partially Implemented / Missing | Tests Available | Integration / Deployment | Remaining Work |
|---|---|---|---|---|---|---|---|
| 1 | Project Architecture and Technical Planning | **COMPLETE AND VERIFIED** | `docs/architecture_deep_dive.md`, `docs/postgres_warehouse_design.md`, `README.md`, 20-phase roadmap docs. | Minor README portfolio overhaul pending. | Doc review | N/A | Update `README.md` with live URL & Live vs. Mocked matrix. |
| 2 | Development Environment and Repository Setup | **COMPLETE AND VERIFIED** | Python 3.12, `analytics/dbt/.venv/`, `.env.example`, `.gitignore`, `.neon`, Node 22/Next 15 frontend. | Stray untracked file `"tatus --short"` and unreviewed `img1.png` in root. | `backend/tests/test_config.py` | Local dev working; working tree dirty (uncommitted Stage 1–3). | Clean stray file; commit/push when ready. |
| 3 | Dataset Exploration and Data Contract | **COMPLETE AND VERIFIED** | `docs/dataset_contract.md`, `docs/dataset_profile_online_retail_ii.md`, `analytics/profiling/`, `analytics/config/stockcode_classification.yaml`. | None. | Profiling & seed checks | Authoritative contract locked (SHA-256 recorded). | None. |
| 4 | Raw Data Ingestion Pipeline | **COMPLETE AND VERIFIED** | `analytics/ingest_online_retail_ii.py`, extracted JSONL.GZ provenance, idempotent validation. | None. | `tests/test_ingest_online_retail_ii.py` | Feeds raw warehouse loader. | Re-run full `tests/` suite before release tag. |
| 5 | PostgreSQL Warehouse and Data Loading | **COMPLETE AND VERIFIED** | `infrastructure/postgres/001_warehouse_schema.sql`, `analytics/load_online_retail_ii.py`, 1,067,371 rows loaded into Neon `dev` `raw.online_retail_ii` with `SKIPPED_ALREADY_VALID` verified. | None for dev warehouse. | `tests/test_load_online_retail_ii.py` | Neon `dev` (`br-muddy-flower-bi2kleeb`). Note: **separate** app branch password was exposed earlier and needs rotation. | Rotate compromised `neondb_owner` password on app branch. |
| 6 | dbt Staging and Deterministic Classification | **COMPLETE AND VERIFIED** | `staging.stg_online_retail_ii__source_audit` (1,067,371), `staging.stg_online_retail_ii` (1,033,036), 3 classification seeds, `generate_classification_seeds.py --check`. | None. | `tests/test_generate_classification_seeds.py` + 73/73 dbt tests | Built & validated on Neon `dev` (PG 18.7, dbt 1.9.11). | None. |
| 7 | Intermediate Models and Analytical Marts | **COMPLETE AND VERIFIED** | `dim_trading_calendar` (739), `fct_daily_retail_kpis` (739), 4 intermediate models, 8 approved KPIs. | None. | 59/59 dbt tests | Built & validated on Neon `dev`. | None. |
| 8 | Data Quality Baselines and Invariant Testing | **COMPLETE AND VERIFIED** | `intermediate.int_online_retail_ii__dq_baseline` (66 rows), Groups 1–8 measured, Group 9 explicitly `DEFERRED`, 10 invariant tests. | Group 9 freshness deferred (no arrival SLA metadata). | 10/10 dbt invariant tests | Validated on Neon `dev`. | Keep Group 9 documented as `DEFERRED`. |
| 9 | Fault Scenario Design and Ground Truth | **COMPLETE AND VERIFIED** | `analytics/config/fault_scenarios.yaml` (F01–F14 + C01–C05 = 19 scenarios), `analytics/validate_fault_scenarios.py`, catalogue & ground-truth docs. | None. | `tests/test_fault_scenario_catalogue.py` | Canonical YAML consumed by Phases 10–12 & Interactive Lab. | None. |
| 10 | Fault Injection and Replay Framework | **COMPLETE AND VERIFIED** | `analytics/fault_injection/` + Stage 1 264-row synthetic fixture (`fixtures/synthetic_demo.py`). | None. | `tests/test_fault_injection.py` | Reused offline by DQ, anomaly, and Interactive Lab. | Re-run full `tests/` batch prior to release. |
| 11 | Deterministic Data Quality Engine | **IMPLEMENTED BUT NOT FULLY VERIFIED** | `analytics/dq_engine/` evaluating Groups 1–9 (Group 9 `DEFERRED`), rule-to-group mappings audited (F03, F07, F13). | Not wired into a live scheduled warehouse run against Neon. | `tests/test_dq_engine.py`, `test_dq_metrics.py`, `test_dq_rules.py`, `test_dq_scenario_integration.py` | Integrated in Interactive Lab (`F01/F06/F08/F10/F13/C02`) and backend. | Run consolidated `tests/` regression; include Phase 11–12 tests in CI. |
| 12 | Statistical Anomaly Detection | **IMPLEMENTED BUT NOT FULLY VERIFIED** | `analytics/anomaly_detection/` — M1–M5 statistical monitors (PSI, robust median/MAD z-score, two-proportion z-test). Causal rolling-origin backtest verified offline. | **No trained predictive ML model** exists (statistical monitors only — must be stated clearly). Not scheduled live. | `tests/test_anomaly_*.py` (5 files) | Integrated in Interactive Lab (`M1–M3, M5`; `M4` reports `INSUFFICIENT_DATA` on 1-day fixture). | Add Phase 12 tests to CI; keep docs honest about statistical vs. ML. |
| 13 | SQL Analysis, Column Lineage and Blast-Radius Engine | **IMPLEMENTED BUT NOT FULLY VERIFIED** | `analytics/lineage/` using SQLGlot to parse real dbt SQL, build dependency graph (16 relations, 20 edges, 176 columns), and compute blast radius. | Not tested in CI against future dbt package/macro additions. | `tests/test_lineage_*.py` (3 files) | Exposed via `/api/v1/lineage/graph` & `/blast-radius`, React Flow UI, and MCP tools. | Verify edge cases when new dbt models are added. |
| 14 | Deterministic Root-Cause Analysis | **IMPLEMENTED BUT NOT FULLY VERIFIED** | `analytics/root_cause/rca_engine.py` + explainer fusing Phase 11, 12, and 13 evidence into ranked heuristic candidates with contradiction penalties. | Heuristic scores (not calibrated probabilities); needs full `tests/` re-run post-Stage 3. | `tests/test_deterministic_rca.py`, `test_root_cause_*.py` (4 files) | Wired into FastAPI `/analyze`, Phase 16 LangGraph, and Interactive Lab. | Include full RCA suite in CI. |
| 15 | Backend and Incident Management | **IMPLEMENTED BUT NOT FULLY VERIFIED** | FastAPI + SQLAlchemy 2.x + Alembic (`0001`, `0002`, `0003`), incident CRUD, lifecycle transitions, evidence dedup, RCA versioning, CORS 500 fix, public demo mode, Interactive Lab routes. | Local `driftmedic_local.db` was unmigrated in Stage 2.5 (`no such table: incidents`); migration `0003` only verified on SQLite, not yet on PostgreSQL 16 in CI. Public routes lack auth outside Mode B. | `backend/tests/test_backend_api.py`, `test_config.py`, `test_cors_500.py`, `test_interactive_lab.py`, `test_public_demo_mode.py` (all in 42/42 pass) | Deployed earlier to Render (`driftmedic.onrender.com`), but live Vercel↔Render connection previously showed `Failed to fetch`. | Migrate local SQLite; run `0003` on PG 16 in CI; verify live Render health & CORS. |
| 16 | MCP and Agentic Investigation Workflow | **IMPLEMENTED BUT NOT FULLY VERIFIED** | `analytics/investigation/` — MCP SDK Streamable HTTP server (7 tools), LangGraph `StateGraph`, `GoogleGenAIAssistant` (`google-genai`), fallback narrative, citation validation, `PostgresSaver` checkpoint support, MCP loopback bind guard. | **Live Gemini API calls NOT verified.** **Live PostgreSQL `PostgresSaver` checkpoints NOT verified.** No HTTP `resume` route (programmatic only). MCP server has no built-in OIDC middleware (loopback-only by default). | `tests/test_phase16_investigation.py` | Wired into FastAPI `/investigate` & `/investigations`. | Optional live Gemini & PG checkpoint smoke test in private staging; add HTTP resume route if needed. |
| 17 | Branch-Verified Remediation Workflow | **IMPLEMENTED BUT NOT FULLY VERIFIED** | Two separated paths: `UnifiedExecutionOrchestrator` (offline mocked read-only) and persisted Mode B workflow (`remediation_service.py`, 11 `/api/v1/remediation/*` routes, 5 ORM tables, `0003_branch_remediation`, `NeonHttpxTransport`, `GitHubHttpxTransport`, **`PostgresDbtWorkloadExecutor`**, `_default_workload_executor` fail-closed binding). | **Live Neon branch create/delete, real `psycopg` probe, real `dbt` subprocess execution, real GitHub draft PR creation, and real IdP OIDC exchange are NOT live-tested.** **`dbt-core`/`dbt-postgres` is NOT installed in `backend/requirements.txt` or `backend/Dockerfile`.** | `tests/test_phase17_branch_remediation.py`, `test_execution_*.py`, `test_neon_branch_client.py`, `backend/tests/test_phase17_remediation_api.py` (8), `test_phase17_workload_executor.py` (8) — **16/16 PASSED** | All live flags `False`; fail-closed in public demo and Render. | Install `dbt-core`/`dbt-postgres` in staging worker image; run private staging live smoke test with rotated Neon key & staging GitHub repo. |
| 18 | Observability, Evaluation and Security | **IMPLEMENTED BUT NOT FULLY VERIFIED** | Structured JSON logging + redaction (`analytics/observability/logging.py`), Prometheus `/metrics` (Bearer-protected / disabled in prod without token), `LangfuseBridge`, OIDC RS256 + JWKS caching/rotation, RBAC (`analytics/security/rbac.py`), SHA-256 hash-chained audit events, offline evaluation harness (`analytics/evaluation/harness.py`). | **Live Langfuse tracing NOT verified.** Audit chain is tamper-evident app-level hashing, **not WORM/immutable sink**. No KMS/automated key rotation. | `tests/test_phase18_obs_eval_security.py`, `tests/test_execution_auth.py`, `test_execution_audit_log.py` | Logging/metrics/redaction active in backend; Langfuse disabled by default. | Verify live Langfuse only if desired; document WORM/KMS as future infra. |
| 19 | Frontend Workbench and System Integration | **PARTIALLY IMPLEMENTED** | Next.js 15 / React 19 / TS 5.8 / Tailwind 3.4 UI with 10 routes: `/`, `/lab`, `/evaluation`, `/incidents`, `/incidents/[id]`, `/investigations`, `/lineage` (`@xyflow/react`), `/remediation`. Stage 2.5 fixed `AppShell` health probe, `lab` stale-GET race, and stale remediation result clearing. | **No OIDC login / session UI** for Mode B private remediation endpoints. Live Vercel deployment previously displayed `Backend unavailable — Failed to fetch`. No global `/investigations` feed endpoint. No Playwright/automated E2E suite in CI. | `npm run typecheck` + `npm run build` (passed previously) | Local browser audit verified all 6 lab scenarios + mobile layout; live Vercel↔Render needs re-verification. | Verify Vercel `NEXT_PUBLIC_API_BASE_URL` & Render `CORS_ORIGINS`; re-verify browser fixes after local SQLite migration; add Mode B auth UI only when staging IdP exists. |
| 20 | Deployment, CI/CD and Final Validation | **PARTIALLY IMPLEMENTED** | `backend/Dockerfile`, `frontend/Dockerfile`, `docker-compose.yml`, `render.yaml`, `.github/workflows/ci.yml`, `docs/deployment_vercel_render_neon.md`, `docs/phase20_deployment_and_validation.md`. | **CI workflow (`.github/workflows/ci.yml`) is missing:** `test_interactive_lab.py`, `test_cors_500.py`, `test_phase17_remediation_api.py`, `test_phase17_workload_executor.py`, and Phase 9–12 suites. **Docker CLI absent locally** (unverified locally). **`dbt-core`/`dbt-postgres` missing from `backend/requirements.txt` & `backend/Dockerfile`.** All Stage 1–3 changes are **uncommitted**. Live Render/Vercel end-to-end demo **not yet re-verified**. | CI workflow configured (unverified against latest uncommitted edits) | Render free tier (`PUBLIC_DEMO_MODE=true`, `PUBLIC_INTERACTIVE_LAB_ENABLED=false`) + Vercel + Neon app branch. | Update CI workflow, commit/push cleanly, verify GitHub Actions green (incl. PG 16 migration `0003` + Docker builds), verify live Render+Vercel. |

---

## 3. Integration Audit

| Integration | Code Exists | Offline/Mock Tested | Live Verified | Current Verdict / Gap |
|---|---|---|---|---|
| **Frontend ↔ Backend API** | Yes (`api.ts`, `AppShell.tsx`) | Yes (local browser + `test_cors_500.py`) | **Partial** — Vercel live screenshot showed `Failed to fetch` | Verify `NEXT_PUBLIC_API_BASE_URL`, Render `CORS_ALLOWED_ORIGINS`, and wake-up timeout. |
| **PostgreSQL Database (App)** | Yes (SQLAlchemy 2.x + Alembic `0001–0003`) | Yes (SQLite) | `0001`/`0002` migrated on Neon app branch; `0003` **NOT** verified on PG yet | Run `0003_branch_remediation` on PostgreSQL 16 (CI) and migrate local `driftmedic_local.db`. |
| **Neon Integration (Branching)** | Yes (`NeonBranchClient` + `NeonHttpxTransport`) | Yes (`httpx.MockTransport`) | **No** (dev warehouse loaded earlier; disposable child-branch API not live-tested) | Rotate compromised app-branch password; run live disposable branch smoke test in private staging. |
| **GitHub Integration (Draft PR)** | Yes (`GitHubHttpxTransport`) | Yes (`httpx.MockTransport`) | **No** | Test against a dedicated non-production test branch/repo with least-privilege fine-grained PAT. |
| **OIDC Authentication** | Yes (`OIDCVerifier` + JWKS cache/rotation + FastAPI deps) | Yes (generated RSA-2048 keys) | **No** | Requires real IdP selection (Entra/Auth0/Keycloak/Google) and frontend login flow for Mode B. |
| **RBAC & Permissions** | Yes (`analytics/security/rbac.py` + `require_permission`) | Yes (401/403/SoD tests) | **No** (Mode B disabled in prod/demo) | Public Mode A routes remain intentionally unauthenticated read-only + allowlisted demo. |
| **Statistical / ML Anomaly Detection** | Yes (`M1–M5` statistical monitors) | Yes (causal backtest + fault/control scenarios) | Offline dataset only | **No trained predictive ML model**; statistical monitors only. Keep docs accurate. |
| **SQL Lineage** | Yes (`SQLGlot` parser + blast radius + React Flow) | Yes (16 relations, 20 edges, 176 cols) | Yes (served live from dbt SQL files) | Add regression checks when adding future dbt models. |
| **Root-Cause Analysis (RCA)** | Yes (Phase 14 deterministic engine) | Yes (`test_deterministic_rca.py` + lab) | Yes (deterministic in-process + seeded incident) | Heuristic scores, not calibrated probabilities. |
| **Gemini Integration** | Yes (`GoogleGenAIAssistant` via `google-genai`) | Yes (`DeterministicFakeAssistant` + fallback) | **No** | Requires `GEMINI_API_KEY` smoke test if live narrative generation is desired. |
| **Langfuse Integration** | Yes (`LangfuseBridge`, fail-safe) | Yes (disabled/redaction tests) | **No** | Optional (`LANGFUSE_ENABLED=false`). |
| **Docker** | Yes (`backend/Dockerfile`, `frontend/Dockerfile`, `docker-compose.yml`) | `NEEDS INVESTIGATION` (no local Docker CLI) | CI-only | **Missing `dbt-core`/`dbt-postgres`** in backend image for live Phase 17 execution. |
| **CI/CD** | Yes (`.github/workflows/ci.yml`) | Outdated relative to uncommitted Stage 1–3 files | Last pushed commit `94008e6` | Add Stage 1–3 & Phase 9–12 test files to `ci.yml` and verify PG 16 migration `0003`. |
| **Monitoring & Observability** | Yes (JSON logs, redaction, Prometheus `/metrics`) | Yes (Bearer auth + prod disable tests) | **No** (no Prometheus scraper/alerts configured) | Basic observability implemented; alerting/dashboards are future ops work. |
| **Security Controls** | Yes (fail-closed flags, `shell=False`, redaction, AST checks, SoD, `CLEANUP_FAILED`, MCP loopback guard) | Yes | Partial (live IdP/WORM absent) | **Critical:** Rotate previously exposed Neon `neondb_owner` password immediately. |

---

## 4. Current Project Stability Snapshot

- **Git working tree:** Dirty on `main` (`94008e6`), containing **42 modified tracked files** and **26 untracked files/directories** across Stage 1, Stage 2, Stage 2.5, Stage 3, and the new `workload_executor.py` + tests.
- **Unwanted/review items in root:** `"tatus --short"` (accidental shell typo file) and `img1.png` (needs keep/remove decision).
- **Known security issue:** The Neon app-branch `neondb_owner` password appeared in earlier conversation/screenshots and **must be treated as compromised and rotated**.
- **Deployment safety:** `render.yaml` safely keeps `PUBLIC_DEMO_MODE="true"`, `PUBLIC_INTERACTIVE_LAB_ENABLED="false"`, `BRANCH_VERIFICATION_LIVE_ENABLED="False"`, `GITHUB_PR_LIVE_ENABLED="False"`, `LANGFUSE_ENABLED="false"`.
- **Test stability note:** `backend/tests/test_interactive_lab.py::test_rate_limit_and_payload_size` previously flaked under heavy parallel CPU load due to its 60s sliding window, but passed cleanly inside the `42/42` full `backend/tests` run (`111.81s`).

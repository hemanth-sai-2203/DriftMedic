# DriftMedic

**Branch-Verified Data Pipeline Incident Triage & Remediation Workbench**

DriftMedic is a portfolio-grade, single-team data-engineering and agentic-AI workbench for diagnosing analytics-pipeline failures and silent data-quality regressions. It pairs deterministic data-quality rules, statistical anomaly monitors, SQLGlot column lineage, heuristic root-cause ranking, a FastAPI incident backend, a bounded LangGraph investigation workflow, and a fail-closed remediation lifecycle.

> **Core principle:** Diagnose with verifiable evidence first. Keep the LLM strictly as an evidence-grounded narrative assistant — never the source of truth. Never hide an upstream data fault with a downstream SQL patch.

---

## Problem Statement

Modern analytics pipelines rarely fail loudly with clean stack traces. More often, they fail **silently** — a 10× unit-price scale shift, unexpected `Customer ID` NULL spikes, join fan-outs, or write-off precedence bugs corrupt daily KPIs without triggering syntax errors. DriftMedic demonstrates how to detect, trace, explain, and safely gate remediation for those failures with traceable evidence.

---

## 3-Minute Recruiter Walkthrough

1. **Overview (`/`)** — Live API counts, severity/status breakdowns, seeded reference incident (`demo-inc-price-scale-001`), and decoupled backend vs. database reachability status.
2. **Interactive Lab (`/lab`)** — Run allowlisted synthetic fault/control scenarios (`F01`, `F06`, `F08`, `F10`, `F13`, `C02`) through the **real** Phase 11 DQ, Phase 12 statistical, Phase 13 lineage, and Phase 14 RCA engines on a compact 264-row deterministic fixture (zero customer data, ephemeral cache).
3. **SQL Lineage & Blast Radius (`/lineage`)** — Click **`Explore in Lineage`** from a lab run or incident evidence item to inspect the real Phase 13 SQLGlot dependency graph (`16 relations, 20 edges, 176 columns`) and highlight impacted downstream models/columns.
4. **Incident Management (`/incidents`, `/incidents/[id]`)** — Inspect persisted evidence, authoritative Phase 14 deterministic RCA rankings, Phase 16 investigation narratives with citation checks, and lifecycle timeline events.
5. **Remediation Validator (`/remediation`)** — Test candidate dbt SQL with the stateless SQLGlot AST validator (blocks destructive DML/DDL, detects `WHERE FALSE` / masking, returns unified diff + SHA-256 hash; never executes SQL or modifies files) and inspect the full Mode B state machine.
6. **Evaluation (`/evaluation`)** — Traceable benchmarks, the 9 approved DQ metric groups, and an upfront **Live vs. Offline vs. Deferred** matrix.

---

## Architecture Overview

```text
UCI Online Retail II workbook (public reference dataset, 1,067,371 rows)
        |
        v
openpyxl extraction -> gzip JSONL + SHA-256 manifest
        |
        v
PostgreSQL warehouse (Neon dev): ops / raw
        |
        v
dbt Core (staging -> intermediate -> marts; 1,033,036 canonical rows, 739-day calendar)
        |
        +-------------------+
        |                   |
        v                   v
Phase 11 DQ engine     Phase 12 statistical monitors (M1–M5)
(9 metric groups)      (PSI, Median/MAD + IQR, two-prop z-test)
        |                   |
        +---------+---------+
                  |
                  v
       Phase 13 SQLGlot lineage & column blast radius
                  |
                  v
       Phase 14 deterministic RCA (heuristic ranking)
                  |
                  v
       FastAPI Incident Backend (SQLAlchemy 2.x, Alembic 0001–0003)
                  |
                  v
       Phase 16 LangGraph Investigation + MCP (7 allowlisted tools)
       (Optional Gemini narrative — citation-validated fallback)
                  |
                  v
       Next.js 15 Workbench UI (@xyflow/react)

Separate safety-gated Phase 17 paths (all live flags FALSE by default):
- UnifiedExecutionOrchestrator: offline mocked read-only audit flow.
- Branch-Verified Remediation (Mode B): RS256 OIDC + RBAC + SoD +
  PostgresDbtWorkloadExecutor + Neon child branch + Draft GitHub PR.
```

Deep dive: [docs/architecture_deep_dive.md](docs/architecture_deep_dive.md).

---

## Key Features & Honest Technical Scope

- **Data Observability Pipeline (Phases 3–10):** Public UCI Online Retail II reference workbook (*not independently collected*), SHA-256-verified extraction, PostgreSQL bulk load (`1,067,371` raw → `1,033,036` canonical staged rows), 7-class deterministic stock-code classification, 8 approved daily KPIs, 66-row DQ baseline table (`52` match / `13` info / `1` Group 9 freshness deferred), and 19 fault/control scenarios (`F01–F14`, `C01–C05`).
- **Deterministic Data Quality Engine (Phase 11):** 9 approved metric groups distinguishing hard invariants, expected historical behavior, legitimate business controls, and deferred freshness checks.
- **Statistical Anomaly Detection (Phase 12):** 5 causal statistical monitor families (`M1–M5`): PSI, robust Median/MAD with IQR fallback, and two-proportion z-tests. Rolling-origin backtest: `137` comparable days, `959` checks, `65` flagged (`0.0678` flag rate). **No trained predictive ML model is claimed or included in this release.**
- **SQL Lineage & Blast Radius (Phase 13):** SQLGlot parses actual `analytics/dbt/models/*.sql` files into model- and column-level graphs (`16` relations, `20` edges, `176` columns) without database execution.
- **Deterministic Root-Cause Analysis (Phase 14):** Fuses Phase 11–13 evidence with contradiction penalties. **Scores are heuristic rankings, not calibrated probabilities.**
- **MCP & Bounded Agentic Investigation (Phase 16):** LangGraph `StateGraph` + 7 allowlisted tools exposed both in-process and over Streamable HTTP MCP (loopback-guarded by default). Gemini (`google-genai`) is optional and strictly narrative-only with automatic stripping of unsupported citations and deterministic offline fallback.
- **Branch-Verified Remediation & Workload Executor (Phase 17):** Persisted Mode B workflow (`11` `/api/v1/remediation/*` routes, `5` ORM tables, Alembic `0003_branch_remediation`, SHA-256 hash-chained audit events). `PostgresDbtWorkloadExecutor` runs `compile`/`test` (before) and `compile`/`run`/`test` (after) with `shell=False`, isolated temp workspaces, read-only PostgreSQL probe, env-var-only `profiles.yml`, secret redaction, and `CLEANUP_FAILED` approval/handoff blocking. **All live remediation flags default to `false`.**
- **Observability, Evaluation & Security (Phase 18):** Structured JSON logging with recursive secret redaction, correlation IDs, Bearer-protected Prometheus `/metrics` (disabled in production without token), RS256 OIDC + JWKS caching/rotation, RBAC, SoD, and offline evaluation harness.

---

## Capability Matrix (Honest Status)

| Status | Capabilities |
|---|---|
| **IMPLEMENTED AND VERIFIED** | Phases 1–10 warehouse/dbt pipeline (`1,067,371` raw → `1,033,036` canonical, `143` dbt tests logged PASS on Neon `dev`); Phase 11 DQ (`F01–F14`/`C01–C05`); Phase 12 statistical monitors (`M1–M5`, causal backtest); Phase 13 SQLGlot lineage & blast radius; Phase 14 deterministic RCA; Phase 15 FastAPI backend & SQLite Alembic `0001–0003`; Interactive Lab (`6` synthetic scenarios, deterministic clock); stateless SQL patch validator; Next.js 15 workbench (`10/10` routes built & typechecked); `tests/` **`216/216`** passed; `backend/tests/` **`42/42`** passed; Phase 19 API journey & `403` security boundaries verified. |
| **IMPLEMENTED, OFFLINE-TESTED** | Phase 16 live Gemini API calls (tested with `DeterministicFakeAssistant`) & live `PostgresSaver` checkpoints (tested with `MemorySaver`); Phase 17 `NeonHttpxTransport`, `GitHubHttpxTransport`, `PostgresDbtWorkloadExecutor` (`16/16` tests with mocked HTTP & stubbed subprocesses); standalone RS256 OIDC/JWKS verifier (tested with generated RSA-2048 keys); optional `LangfuseBridge`; Alembic `0003_branch_remediation` on **PostgreSQL 16** (configured in CI; awaits push); `backend/Dockerfile.staging-worker` build (Docker unavailable locally; configured in CI). |
| **LIVE-VERIFIED** | Neon `dev` warehouse bulk load + dbt staging/marts/baseline validation (Phases 5–8); earlier Neon app-branch migration `0001–0002` + demo seed *(password rotation pending)*; local SQLite `0001–0003` + seeded demo API; earlier CI run for pre-branch commit `28b5776`. *(Current live Render/Vercel connectivity & `feat/wave1-wave2-integration` CI run are **not** yet verified.)* |
| **DEFERRED** | OIDC frontend login UI / BFF sessions; multi-tenant SaaS & multi-user account management; global `GET /api/v1/investigations` feed endpoint; WORM remote immutable audit storage & KMS key rotation; scheduled always-on production pipeline polling; automated Playwright/Cypress browser E2E suite. |

---

## Technology Stack

| Layer | Technologies |
|---|---|
| Data & Warehouse | Python 3.12, `openpyxl`, gzip JSONL, SHA-256, PostgreSQL (Neon), dbt Core `1.9.11`, `dbt-postgres` `1.9.1` |
| Quality & Analytics | Deterministic rules, `Decimal` arithmetic, PSI, Median/MAD + IQR, two-proportion z-test, SQLGlot |
| Backend & API | FastAPI, Pydantic v2, SQLAlchemy 2.x, Alembic (`0001–0003`), `psycopg` v3, `httpx`, `prometheus-client` |
| Agentic & Security | LangGraph, Python MCP SDK (Streamable HTTP), `google-genai`, `cryptography` (RS256 OIDC/JWKS), RBAC |
| Frontend | Next.js 15 (App Router), React 19, TypeScript 5.8, Tailwind CSS 3.4, `@xyflow/react`, `lucide-react` |
| Delivery | Docker (lean public backend, separate staging worker with dbt, multi-stage frontend), Docker Compose, GitHub Actions, Render, Vercel |

---

## Run Locally

### 1. Backend (SQLite local dev)
```powershell
python -m pip install -r backend/requirements.txt
$env:APP_ENV="development"
$env:DATABASE_URL="sqlite:///./driftmedic_local.db"
$env:PUBLIC_DEMO_MODE="true"
$env:PUBLIC_INTERACTIVE_LAB_ENABLED="true"
alembic -c backend/alembic.ini upgrade head
python -m backend.scripts.seed_demo
uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
```

### 2. Frontend
```powershell
npm --prefix frontend ci
$env:NEXT_PUBLIC_API_BASE_URL="http://127.0.0.1:8000/api/v1"
npm --prefix frontend run dev
```

### 3. Docker Compose (requires local Docker)
Set `POSTGRES_PASSWORD` in `.env`, then run:
```bash
docker compose up --build
```

---

## Testing Instructions

```powershell
# Compile check
python -m compileall -q analytics backend

# General analytics, DQ, anomaly, lineage, RCA, investigation, execution & security (216 tests)
python -m pytest tests/ -q

# Backend API, Interactive Lab, CORS 500, Phase 17 API & workload executor (42 tests)
python -m pytest backend/tests -q

# Frontend typecheck & production build
npm --prefix frontend run typecheck
npm --prefix frontend run build
```

---

## Deployment Architecture

Three strictly separated environments:
- **Local Development:** SQLite or Docker Compose (`postgres:16-alpine`), live remediation disabled.
- **Public Portfolio Demo:** Vercel (`frontend/`) + Render free tier (`backend/Dockerfile`, lean — no dbt) + separate Neon demo DB (`PUBLIC_DEMO_MODE=true`; all live remediation flags `false`).
- **Private Staging Worker:** Dedicated [backend/Dockerfile.staging-worker](backend/Dockerfile.staging-worker) containing `dbt-core==1.9.11` & `dbt-postgres==1.9.1`, never deployed to public Render.

See [docs/deployment_vercel_render_neon.md](docs/deployment_vercel_render_neon.md), [docs/staging_worker_setup.md](docs/staging_worker_setup.md), and [docs/release_checklist.md](docs/release_checklist.md).

---

## Current Limitations

- Offline-first workbench — not an always-on scheduled production monitor.
- Phase 12 uses statistical monitors (no trained predictive ML model).
- Phase 14 RCA scores are heuristic rankings (not calibrated probabilities).
- Real Neon disposable child-branch provisioning, real `dbt` execution, real Gemini calls, real Langfuse tracing, real OIDC IdP exchange, and real GitHub draft PR creation have **not** been live-tested.
- Local audit log files and app-level `remediation_audit_events` hash chains provide tamper detection, not WORM immutable storage or per-user cryptographic non-repudiation.
- Public demo mode enforces read-only core APIs; `PUBLIC_INTERACTIVE_LAB_ENABLED` remains `false` in `render.yaml` until explicitly turned on after live verification.

---

## Documentation

- [Architecture Deep Dive](docs/architecture_deep_dive.md)
- [Dataset Contract](docs/dataset_contract.md)
- [Deterministic DQ Engine](docs/deterministic_dq_engine.md)
- [Statistical Anomaly Detection](docs/statistical_anomaly_detection.md)
- [SQL Lineage & Blast Radius](docs/phase13_sql_lineage_and_blast_radius.md)
- [Deterministic Root-Cause Analysis](docs/phase14_deterministic_rca.md)
- [MCP & Agentic Investigation](docs/phase16_mcp_agentic_investigation.md)
- [Branch-Verified Remediation](docs/phase17_branch_verified_remediation.md)
- [Observability, Evaluation & Security](docs/phase18_observability_evaluation_security.md)
- [Frontend Workbench (Phase 19)](docs/phase19_frontend_workbench.md)
- [Deployment & CI Validation (Phase 20)](docs/phase20_deployment_and_validation.md)
- [Vercel + Render + Neon Deployment Guide](docs/deployment_vercel_render_neon.md)
- [Private Staging Worker Setup](docs/staging_worker_setup.md)
- [Release Readiness Checklist](docs/release_checklist.md)

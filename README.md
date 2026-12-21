# DriftMedic

**Branch-Verified Data Pipeline Incident Triage and Remediation Workbench**

DriftMedic investigates, diagnoses, and safely stages remediations for both explicit pipeline failures and silent data-quality regressions in analytics pipelines built on PostgreSQL and dbt. Candidate SQL/dbt patches are validated against SQLGlot safety rules and verified on an isolated Neon child branch before explicit human approval and draft GitHub PR handoff.

## Core Architecture

- **Data Pipeline (Phases 1–10):** UCI Online Retail II ingestion, PostgreSQL warehouse DDL, dbt staging/intermediate/marts, DQ baselines/invariants, canonical fault catalogue, and offline fault-injection replay.
- **Quality & Statistical Anomaly Detection (Phases 11–12):** Deterministic DQ rule engine and causal statistical anomaly monitors (PSI, median/MAD robust z-scores, two-proportion z-tests; no predictive ML model).
- **Lineage & Deterministic RCA (Phases 13–14):** SQLGlot model/column lineage, blast-radius analysis, and authoritative deterministic root-cause ranking.
- **Backend & Incident Management (Phase 15):** FastAPI, SQLAlchemy 2.x, Alembic migrations (`backend/alembic.ini`), and PostgreSQL-compatible persistence.
- **Agentic Investigation (Phase 16):** Python MCP SDK Streamable HTTP server (`analytics/investigation/mcp_server.py`), bounded LangGraph workflow, optional Gemini API integration (`google-genai`), and PostgreSQL/in-memory checkpointing.
- **Branch-Verified Remediation (Phase 17):** Patch validation, fail-closed Neon disposable child-branch client, before/after DQ comparison, SoD approval gate bound to SHA-256 patch hash, and draft GitHub PR handoff (all live flags default to `False`).
- **Observability, Evaluation & Security (Phase 18):** JSON structured logging with secret redaction, Prometheus metrics (`GET /metrics`), optional Langfuse bridge, RS256 OIDC verification, least-privilege RBAC, hash-chained HMAC audit log, and offline evaluation harness.
- **Frontend Workbench (Phase 19):** Next.js 15 App Router (`next@15.5.31`), React 19, strict TypeScript, Tailwind CSS, and React Flow lineage visualization.
- **Deployment & CI/CD (Phase 20):** Backend/frontend Dockerfiles, `docker-compose.yml`, and `.github/workflows/ci.yml` with ephemeral PostgreSQL 16 integration testing.

## Repository Structure

```text
DriftMedic/
├── analytics/
│   ├── anomaly_detection/   # Statistical anomaly detection (M1–M5)
│   ├── branch_remediation/  # Patch validator, verifier, approval gate, PR handoff
│   ├── config/              # StockCode & fault scenario YAML specs
│   ├── dbt/                 # dbt staging, intermediate, marts, seeds, tests
│   ├── dq_engine/           # Deterministic DQ evaluation engine
│   ├── evaluation/          # Offline evaluation harness
│   ├── execution/           # OIDC auth, signed audit log, Neon/Postgres/dbt adapters
│   ├── fault_injection/     # Fault injection & replay framework
│   ├── investigation/       # MCP server, LangGraph workflow, Gemini, checkpoints
│   ├── lineage/             # SQLGlot lineage & blast-radius engine
│   ├── observability/       # Structured logging, metrics, Langfuse bridge
│   ├── profiling/           # Reproducible dataset profiling script
│   ├── remediation/         # Remediation catalogue, risk, dry-run workflow
│   ├── root_cause/          # Authoritative deterministic RCA engine
│   ├── sandbox/             # Option A offline fixture sandbox
│   └── security/            # Least-privilege RBAC matrix
├── backend/                 # FastAPI app, Alembic migrations, Dockerfile, tests
├── frontend/                # Next.js App Router workbench, Dockerfile
├── infrastructure/          # PostgreSQL warehouse DDL
├── docs/                    # Architecture, dataset, and phase documentation
├── tests/                   # Offline analytics, investigation, security, remediation tests
├── .github/workflows/ci.yml # GitHub Actions CI (Postgres, backend, frontend, containers)
├── docker-compose.yml       # Local/self-hosted multi-service deployment
└── .env.example             # Safe environment variable placeholders
```

## Local Setup & Verification

```powershell
# Alembic migration discovery (from repo root)
alembic -c backend/alembic.ini history

# Backend compile & core offline tests (Phases 13–18 + FastAPI)
python -m compileall -q analytics backend
python -m pytest tests/test_lineage_parser.py tests/test_lineage_graph.py tests/test_lineage_blast_radius.py tests/test_deterministic_rca.py tests/test_phase16_investigation.py tests/test_phase17_branch_remediation.py tests/test_phase18_obs_eval_security.py backend/tests/test_backend_api.py -v

# Frontend install, typecheck, and production build
npm --prefix frontend ci
npm --prefix frontend run typecheck
npm --prefix frontend run build
```

Run with Docker Compose (requires `.env` with `POSTGRES_PASSWORD`):

```bash
docker compose up --build
```

## Status & Limitations

All **20 official roadmap phases** are implemented. Live external integrations remain disabled or require operator-supplied credentials:

- **Live remediation flags:** `BRANCH_VERIFICATION_LIVE_ENABLED`, `GITHUB_PR_LIVE_ENABLED`, `ACTION_EXECUTION_ENABLED`, `SANDBOX_LIVE_EXECUTION_ENABLED`, `NEON_BRANCH_PROVISIONING_ENABLED`, `POSTGRES_LIVE_CONNECTION_ENABLED`, and `DBT_LIVE_INVOCATION_ENABLED` all default to `False`.
- **External services:** Live Neon branch mutations, Gemini API calls, Langfuse tracing, OIDC IdP JWKS fetching, and GitHub PR creation require explicit configuration and credentials.
- **Documentation:** See [docs/phase20_deployment_and_validation.md](docs/phase20_deployment_and_validation.md) for deployment details and [docs/deferred_enhancements.md](docs/deferred_enhancements.md) for the deferred backlog.

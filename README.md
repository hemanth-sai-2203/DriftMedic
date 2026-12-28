# DriftMedic

**Branch-Verified Data Pipeline Incident Triage & Remediation Workbench**

DriftMedic is a data-engineering and agentic-AI project for investigating analytics-pipeline failures and silent data-quality regressions. It combines deterministic data-quality checks, statistical anomaly detection, SQL/column lineage, evidence-based root-cause ranking, an incident-management API, a bounded LangGraph investigation workflow, and a human-gated remediation design.

> **Core principle:** Diagnose with verifiable evidence first. Treat an LLM as an assistant, not as the source of truth. Never hide an upstream data fault with a downstream SQL patch.

## What DriftMedic does

1. Builds a reproducible retail analytics pipeline from the UCI Online Retail II dataset.
2. Checks data contracts and invariants, then detects statistical distribution changes.
3. Parses dbt SQL to understand model and column dependencies and calculate downstream impact.
4. Combines quality, anomaly, and lineage evidence into a deterministic root-cause ranking.
5. Stores incidents, evidence, analyses, investigation results, and lifecycle events through FastAPI.
6. Runs a bounded LangGraph investigation using allowlisted tools and can ask Gemini to explain verified findings.
7. Provides a controlled remediation workflow: validate a proposed SQL patch, verify it in an isolated-branch workflow, require a separate human approver, then prepare a draft GitHub PR handoff.

**Scope note:** This is not currently an always-on production monitoring service. Detection/evaluation is reproducible and CLI-driven; incidents and evidence enter the workbench through APIs. Live Neon branch mutation, actual remediation execution, Gemini calls, Langfuse tracing, OIDC-provider integration, and GitHub PR creation require explicit configuration and are disabled or not verified in the current offline-first release.

**Public demo data boundary:** `PUBLIC_DEMO_MODE=true` rejects all HTTP `POST`, `PUT`, `PATCH`, and `DELETE` requests while allowing anonymous reads. The public deployment must use a separate demo database containing only intentionally public synthetic demonstration records; never point it at development or production data. CORS restricts which browser origins may read responses, but CORS is not authentication and does not prevent direct HTTP clients from calling the API. Live branch execution, remediation, and GitHub PR creation must remain disabled for the public demo.

## Architecture at a glance

```text
UCI Online Retail II workbook
        |
        v
openpyxl extraction -> gzip JSONL + checksummed manifest
        |
        v
PostgreSQL warehouse: ops / raw
        |
        v
dbt: staging -> intermediate -> marts
        |
        +-------------------+
        |                   |
        v                   v
Phase 11 DQ engine     Phase 12 statistical monitors
        |                   |
        +---------+---------+
                  |
                  v
       Phase 13 SQL/column lineage
                  |
                  v
       Phase 14 deterministic RCA
                  |
                  v
       FastAPI incident workbench
       (incidents, evidence, analyses, events)
                  |
                  v
       Phase 16 LangGraph investigation
       |              |               |
       |              |               +--> Gemini narrative (optional)
       |              +--> SQLGlot lineage/blast-radius tools
       +--> allowlisted incident/evidence/RCA tools
                  |
                  v
       Next.js workbench UI

Separate controlled workflows:
- Phase 17 UnifiedExecutionOrchestrator: offline, mocked, read-only execution/audit flow.
- Phase 17 branch_remediation: candidate patch validation -> verification -> human approval -> draft PR handoff.
```

For the full explanation—including the two different orchestrators, MCP, Gemini's exact role, safety controls, and implementation limitations—read **[The Architecture Deep Dive](docs/architecture_deep_dive.md)**.

## Technology stack

| Area | Tools | Why they are used |
|---|---|---|
| Data extraction | Python 3.12, openpyxl, gzip, JSON Lines, SHA-256 | Read the workbook, preserve original rows, and create reproducible extracts with provenance. |
| Warehouse | PostgreSQL, SQL, COPY bulk loading | Store source-faithful raw records and ingestion metadata. |
| Transformations | dbt Core, dbt-postgres, YAML seeds/tests | Build canonical staging data, reusable intermediate models, and analytical marts. |
| Quality & statistics | Python, Decimal, deterministic rules, PSI, median/MAD, two-proportion z-test | Detect contract violations and unusual data shifts without claiming a trained ML model. |
| SQL understanding | SQLGlot | Parse dbt SQL into syntax trees, derive column lineage, and calculate blast radius without executing SQL. |
| Incident API | FastAPI, Pydantic, SQLAlchemy 2.x, Alembic | Validate requests, expose incident endpoints, persist records, and migrate the application schema. |
| Investigation | LangGraph, Python MCP SDK, Google GenAI SDK | Coordinate a bounded investigation, expose read-only tools, and optionally write an evidence-grounded narrative. |
| Verification & security | Neon client adapters, cryptography, RS256 OIDC verifier, SHA-256/HMAC audit log | Model isolated-branch checks, identity/SoD controls, and tamper-evident audit records. |
| Frontend | Next.js 15, React 19, TypeScript, Tailwind CSS, React Flow | Display incidents, investigation results, dashboards, and model lineage. |
| Delivery | Docker, Docker Compose, GitHub Actions | Package the services and validate migrations, tests, frontend build, and container builds. |

## Repository map

```text
analytics/
  anomaly_detection/   # Phase 12 statistical monitors
  branch_remediation/  # Phase 17 patch validation, verification, approval, PR handoff
  dbt/                 # dbt project, SQL models, seeds, tests
  dq_engine/           # Phase 11 deterministic data-quality evaluator
  evaluation/          # Offline quality/lineage/RCA/agent evaluation helpers
  execution/           # Phase 17 execution orchestrator, auth, adapters, audit log
  fault_injection/     # Controlled faults, replay, manifests, baseline fixtures
  investigation/       # Phase 16 LangGraph, tool registry, MCP server, Gemini
  lineage/             # Phase 13 SQLGlot model/column graph and blast radius
  observability/       # Structured logs, correlation IDs, metrics, optional Langfuse
  root_cause/          # Phase 14 authoritative deterministic RCA
  sandbox/             # Isolated artifact-bundle handling
  security/            # RBAC policy definitions

backend/               # FastAPI app, SQLAlchemy models, Alembic migrations, tests
frontend/              # Next.js App Router workbench
infrastructure/        # PostgreSQL warehouse DDL
docs/                  # Dataset contract, phase docs, architecture guide
tests/                 # Offline analytics, investigation, and remediation tests
.github/workflows/     # GitHub Actions CI
docker-compose.yml     # PostgreSQL + migration + backend + frontend
```

## Key architecture concepts

### Deterministic analytics before AI

- **Phase 11:** Nine groups of deterministic data-quality checks.
- **Phase 12:** Five statistical monitor families (M1–M5): PSI, robust median/MAD z-scores, and two-proportion z-tests. There is no trained predictive ML model in this release.
- **Phase 13:** SQLGlot parses dbt SQL and builds model- and column-level dependency graphs.
- **Phase 14:** A deterministic engine ranks candidate causes. Scores are heuristic rankings, not calibrated probabilities.
- **Phase 16:** LangGraph coordinates the investigation. Gemini is optional and only drafts a narrative from supplied evidence and the authoritative Phase 14 report.

### Two different orchestration systems

- **LangGraph investigation workflow (`analytics/investigation/workflow.py`):** coordinates incident loading, evidence assessment, lineage gathering, deterministic RCA, narrative generation, citation validation, and finalization.
- **Unified execution orchestrator (`analytics/execution/orchestrator.py`):** a separate Phase 17, offline-only, mocked read-only execution/audit state machine. It is not the LangGraph workflow and does not perform candidate SQL remediation.

The separate **branch-remediation package** (`analytics/branch_remediation/`) handles patch validation, branch-verification control flow, approval, and draft-PR handoff. Its live integrations remain disabled by default.

### MCP is an interface, not the investigator's brain

The MCP server exposes seven allowlisted investigation tools over Streamable HTTP. The LangGraph workflow currently calls the shared Python `InvestigationToolkit` directly; it does not make an MCP network call to itself. See the architecture guide for the tool-by-tool explanation.

## Verification

GitHub Actions for commit **`28b5776`** completed successfully:

- Backend: PostgreSQL 16 migration workflow, compile check, and selected offline test suites.
- Frontend: npm install, TypeScript typecheck, and production build.
- Containers: Docker Compose configuration validation and backend/frontend image builds.

[View the successful CI run](https://github.com/hemanth-sai-2203/DriftMedic/actions/runs/50834549632).

Useful local checks from the repository root:

```bash
python -m compileall -q analytics backend
python -m pytest \
  tests/test_lineage_parser.py \
  tests/test_lineage_graph.py \
  tests/test_lineage_blast_radius.py \
  tests/test_deterministic_rca.py \
  tests/test_phase16_investigation.py \
  tests/test_phase17_branch_remediation.py \
  tests/test_phase18_obs_eval_security.py \
  backend/tests/test_backend_api.py -v

npm --prefix frontend ci
npm --prefix frontend run typecheck
npm --prefix frontend run build
```

For local multi-service deployment, create a local `.env` with `POSTGRES_PASSWORD`, then run:

```bash
docker compose up --build
```

## Current limitations and honest status

- The project is offline-first; it does not continuously poll production pipelines on a schedule.
- Live Neon branch provisioning/deletion and live PostgreSQL/dbt remediation execution have not been exercised in this release.
- Live GitHub draft-PR creation is not verified; the handoff is human-gated and live-disabled by default.
- Gemini and Langfuse integrations require credentials and were not exercised by offline CI tests.
- The RS256 OIDC verifier and RBAC modules exist, but full public-facing authentication middleware/login integration is not complete.
- The audit log uses a local JSONL file with SHA-256 chaining and HMAC integrity checks; it is not immutable WORM storage and does not provide per-user cryptographic non-repudiation.
- CI passing proves the checks in the workflow passed; it does not prove every external integration is live or production-ready.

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
- [Frontend Workbench](docs/phase19_frontend_workbench.md)
- [Deployment & CI Validation](docs/phase20_deployment_and_validation.md)

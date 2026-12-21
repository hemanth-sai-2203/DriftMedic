# DriftMedic Architecture Deep Dive

This guide explains what each part of DriftMedic does, why each technology is present, how data moves between components, and what the two orchestration systems do. It describes the implementation in this repository, not an aspirational production architecture.

## 1. The problem

Analytics pipelines can fail loudly or quietly. A loud failure is visible: a dbt model fails, a job exits non-zero, or a database operation errors. A silent regression is more difficult: the pipeline reports success but produces an unexpected row-count drop, NULL increase, duplicate surge, join fan-out, changed distribution, stale data, or incorrect aggregation.

DriftMedic is designed to turn these observations into an explainable investigation. It separates detection, diagnosis, narrative explanation, and remediation approval.

## 2. Complete architecture

```text
                         DATA ENGINEERING FOUNDATION
 UCI Online Retail II XLSX
          | openpyxl
          v
 gzip JSONL extracts + manifest (row counts, fingerprints, checksums)
          | guarded PostgreSQL COPY loader
          v
 PostgreSQL warehouse: ops / raw
          | dbt Core
          v
 staging -> intermediate -> marts
          |
          +----------------------+----------------------+
          |                      |                      |
          v                      v                      v
 PHASE 11 DQ              PHASE 12 statistics     PHASE 13 SQLGlot
 rules/invariants         PSI, robust z,          model + column
 nine metric groups       two-proportion z        lineage + impact
          |                      |                      |
          +----------------------+----------------------+
                                 |
                                 v
                         PHASE 14 RCA
                  normalize evidence, generate
                  candidates, score and rank
                                 |
                                 v
                       FASTAPI APPLICATION
         incidents | evidence | analyses | events | investigations
                                 |
                                 v
                       PHASE 16 LANGGRAPH
     load -> assess -> lineage -> deterministic RCA -> narrate
                                 |
                     +-----------+-----------+
                     |                       |
                     v                       v
               Python toolkit          optional Gemini
               (actual functions)      (explain findings only)
                     ^
                     |
             MCP server exposes the same
             allowlisted tool operations
             to external MCP clients

              NEXT.JS / REACT WORKBENCH
        dashboard | incidents | investigation | lineage | remediation

 SEPARATE PHASE 17 PATHS
   A. UnifiedExecutionOrchestrator:
      preflight -> verify artifacts/identity/SoD -> mocked sandbox
      -> read-only query/dbt test -> cleanup -> signed audit closure

   B. branch_remediation:
      candidate patch -> static validation -> isolated-branch verification
      -> separate human approval -> draft GitHub PR handoff
```

These are separate capabilities, not a single function.

## 3. Data engineering foundation

### Dataset and extraction

The project uses the UCI Online Retail II workbook: two sheets, 1,067,371 source rows in total, and eight business columns: Invoice, StockCode, Description, Quantity, InvoiceDate, Price, Customer ID, and Country. The data contract records the workbook fingerprint, expected counts, overlap rules, exact-deduplication policy, and classification rules.

File: `analytics/ingest_online_retail_ii.py`

- **openpyxl** reads the Excel workbook.
- **gzip + JSON Lines** writes one source row per compressed JSON record.
- **SHA-256** fingerprints the input and generated artifacts.
- A **manifest** records source identity, sheet names, row counts, checksums, provenance, and validation results.

Extraction does not normalize, deduplicate, classify, or discard records. It preserves the source first; cleaning happens downstream.

### PostgreSQL load

File: `analytics/load_online_retail_ii.py`

The loader validates the source and extract checksums, checks that the configured target is the approved development database/branch and not a pooled endpoint, streams gzip JSONL into PostgreSQL with `COPY`, records batch/file provenance in `ops`, and commits atomically only after reconciliation checks pass.

Monetary `Price` values use Python `Decimal` and PostgreSQL numeric types rather than binary floating-point arithmetic.

### Warehouse layers

| Schema | Responsibility |
|---|---|
| `ops` | Ingestion batches, source-file checksums, load counts, provenance. |
| `raw` | Source-faithful rows from the workbook. |
| `staging` | Canonicalized, deduplicated, classified records. |
| `intermediate` | Reusable invoice- and day-level calculations. |
| `marts` | Business-facing KPIs and calendar dimensions. |

The incident application's records are operational application state, not warehouse staging/mart data.

### dbt transformations

Project: `analytics/dbt/`

**dbt Core** manages SQL transformations as a dependency graph.

- **Staging** selects the authoritative copy of overlapping sheet rows, performs exact eight-column deduplication, preserves raw fields alongside normalized values, and applies seven-way record classification.
- **Intermediate** models build reusable invoice metrics and daily sales/returns components.
- **Marts** create the trading calendar and daily retail KPI fact table.

The seven classes are `VALID_SALE`, `CANCELLATION_RETURN`, `NON_MERCHANDISE_FEE`, `ACCOUNTING_ADJUSTMENT`, `INVENTORY_ADJUSTMENT`, `ZERO_PRICE_LINE`, and `ANOMALOUS_RECORD`.

The canonical row count in the data contract is 1,033,036 after overlap and exact-duplicate handling. Non-identical repeated Invoice/StockCode pairs are retained and flagged, not silently deleted.

## 4. Detection and diagnosis

### Phase 11 — deterministic data-quality engine

Package: `analytics/dq_engine/`

Think of this as a strict checklist. It checks row-count reconciliation, overlap and duplicate policies, identifier/date validity, join fan-out, missing batches, and valid-empty-day semantics.

It calculates metrics, evaluates deterministic rules, stores evidence, and returns statuses such as PASS, FAIL, INFORMATIONAL, or DEFERRED. It also verifies that input artifacts were not modified during evaluation. It does not infer root cause.

### Phase 12 — statistical anomaly monitors

Package: `analytics/anomaly_detection/`

This layer catches unusual changes that may not violate a hard contract.

| Monitor | What it watches | Method |
|---|---|---|
| M1 | Invoice-revenue distribution | PSI, distribution summaries, top-invoice share |
| M2 | Quantity distribution | PSI and distribution summaries |
| M3 | Unit-price distribution | PSI and distribution summaries; malformed values handled explicitly |
| M4 | Daily KPIs versus same-weekday history | Median/MAD robust z-score, IQR fallback when MAD is zero |
| M5 | Customer ID NULL rate | Two-proportion z-test |

Chronological calibration/evaluation windows and causal history avoid comparing a date against future observations.

**This is not a trained ML model.** PSI and statistical tests are explainable monitoring methods. There is no trained Isolation Forest, neural network, or predictive ML model in this layer.

### Phase 13 — SQL and column lineage

Package: `analytics/lineage/`

**SQLGlot** parses SQL into an abstract syntax tree (AST), a structured representation of query syntax. DriftMedic uses this structure to understand dependencies without running SQL against a database.

The lineage code loads dbt project/source/seed metadata, resolves supported `ref()`, `source()`, and `var()` constructs, parses PostgreSQL-dialect SQL, identifies input tables/columns for output columns, builds model- and column-level graphs, and traverses downstream dependencies to calculate blast radius.

A model edge means one dbt model depends on another relation. A column edge means an output column derives from an upstream column. Blast radius answers: “If this source column is wrong, which downstream models and columns could be affected?”

The documented project scan found nine dbt models parsed, 20 model edges, 176 column nodes, and 225 column edges. Unsupported or ambiguous constructs produce diagnostics instead of being silently treated as resolved.

### Phase 14 — deterministic root-cause analysis

Package: `analytics/root_cause/`

The RCA engine consumes normalized evidence from Phase 11 DQ findings, Phase 12 statistical anomalies, and Phase 13 lineage/blast-radius results.

Documented heuristic weights:

| Evidence | Weight |
|---|---:|
| Deterministic DQ failure | +40 |
| Statistical anomaly | +25 |
| Lineage corroboration | +20 |
| Cross-phase corroboration | +15 |
| Contradicting passing evidence | -15 |

These are heuristic scores, not probabilities. Reports preserve observed facts, candidate hypotheses, supporting/contradicting evidence, source-versus-transformation classification, and limitations. The engine makes no LLM calls.

## 5. Incident application

### Backend technologies

| Tool | Role |
|---|---|
| FastAPI | HTTP/REST endpoints used by the frontend and other clients. |
| Pydantic | Request and response validation. |
| SQLAlchemy 2.x | Python ORM, database models and sessions. |
| Alembic | Versioned application schema migrations. |
| PostgreSQL | Persistent deployment database; SQLite is also used in offline tests. |

Application tables include `incidents`, `incident_evidence`, `incident_analyses`, `incident_events`, and `incident_investigations`.

The backend does not invent evidence. A caller creates an incident and attaches evidence through the API. The incident service reassembles stored DQ/anomaly evidence and invokes the real Phase 14 engine.

Useful endpoints:

- `POST /api/v1/incidents`
- `POST /api/v1/incidents/{id}/evidence`
- `POST /api/v1/incidents/{id}/analyze`
- `POST /api/v1/incidents/{id}/investigate`
- `GET /api/v1/incidents/{id}/investigations`
- `GET /api/v1/lineage/graph`
- `GET /api/v1/lineage/blast-radius`

Lifecycle transitions are checked by the service; arbitrary status jumps are rejected.

## 6. Phase 16 — LangGraph investigation orchestrator

File: `analytics/investigation/workflow.py`

### What is an orchestrator?

An orchestrator coordinates specialised components. It decides which step runs next, passes the current state to that step, handles conditional paths, and ensures the process completes under defined limits.

In DriftMedic, DQ checks data, lineage parses SQL dependencies, RCA ranks evidence, the toolkit exposes functions, LangGraph coordinates the steps, and Gemini may write a readable explanation.

### The graph

LangGraph `StateGraph` defines a directed workflow with typed state:

1. **`load_incident`** — retrieves the incident and its evidence using the toolkit.
2. **`assess_evidence`** — checks whether evidence exists and whether Phase 11 DQ and Phase 12 anomaly evidence are represented.
3. **`gather_lineage`** — builds the dbt lineage summary and calculates blast radius for up to three distinct relation/column pairs found in evidence.
4. **`run_rca`** — calls the deterministic Phase 14 service and records the analysis ID/report.
5. **`generate_narrative`** — asks the configured assistant to summarise the supplied incident, evidence, RCA report, and missing information.
6. **`validate_narrative`** — removes citation IDs that are not in the known evidence/analysis/candidate ID set and records invalid citations.
7. **`finalize`** — returns COMPLETED, INCONCLUSIVE, or FAILED based on state and evidence.

Normal route:

```text
START -> load_incident -> assess_evidence -> gather_lineage
      -> run_rca -> generate_narrative -> validate_narrative
      -> finalize -> END
```

If there are no evidence items, the graph skips lineage and RCA and explains what is missing. If the incident cannot be loaded, it fails early. Default bounds are 10 iterations, 12 tool calls, and 60 seconds.

### Is it fully autonomous?

No. It is a **bounded, pre-wired state graph**, not an unrestricted LLM agent that invents its plan, executes arbitrary tools, or loops until it decides to stop. The code fixes the sequence and conditional routes, making the investigation inspectable and testable.

### Gemini's role

File: `analytics/investigation/gemini_client.py`

Gemini is an optional narrative assistant. It receives structured evidence and the Phase 14 report, then returns a summary, cited evidence IDs, and unresolved questions.

The system instruction prohibits it from inventing evidence, changing deterministic scores, creating SQL patches, or executing SQL/dbt. DriftMedic validates cited IDs against IDs actually available. If the key is missing or the call fails, a deterministic fallback narrative is produced.

> **The deterministic engines decide what the evidence supports; Gemini only helps express those findings in readable language.**

### LangGraph checkpoints

A checkpoint is a saved workflow-state snapshot associated with a thread ID. It allows a graph to resume from saved state.

- `MemorySaver` is used for offline/local tests.
- `PostgresSaver` is available when `LANGGRAPH_CHECKPOINT_DATABASE_URL` is configured.

Offline CI does not prove live PostgreSQL checkpoint persistence; that backend must be configured and verified separately.

## 7. MCP — what it is and how it is used

**MCP (Model Context Protocol)** is a standard way for an AI-capable client to discover and call tools provided by another process.

The MCP server is in `analytics/investigation/mcp_server.py`. It uses the Python MCP SDK and Streamable HTTP transport. It exposes seven tools:

1. `get_incident`
2. `list_incident_evidence`
3. `list_incident_analyses`
4. `get_analysis_report`
5. `build_dbt_lineage_summary`
6. `calculate_column_blast_radius`
7. `run_deterministic_rca`

Implementations live in `InvestigationToolkit` (`tool_registry.py`), which maps tool names to actual Python functions and existing backend/analytics services. It enforces an allowlist and tool-call limit and records tool-call results.

**Important:** The MCP server is a protocol-facing interface for MCP-compatible clients. The internal LangGraph workflow currently calls `InvestigationToolkit.dispatch(...)` directly in Python. It does not call the MCP server over HTTP. Both paths reuse the same underlying functions.

Arbitrary SQL execution, dbt write operations, Neon branch creation, and patch application are deliberately not exposed as investigation MCP tools.

## 8. Phase 17 has two separate workflows

### A. UnifiedExecutionOrchestrator — offline read-only execution/audit simulation

File: `analytics/execution/orchestrator.py`

This orchestrator accepts paths to evaluation/investigation/plan/bundle artifacts, a recommendation ID, and submitter/approver/executor tokens.

Its major steps are:

1. **Idempotency check** — derives a key from artifact bundle ID and recommendation ID and blocks duplicate run IDs.
2. **Preflight** — checks bundle, recommendation, plan age, identities, role/SoD constraints, query catalogue, and static dbt read-only safety.
3. **Artifact verification** — verifies SHA-256 checksums and fingerprints.
4. **Identity and approval verification** — verifies RS256 OIDC tokens and separation of duties.
5. **Sandbox preparation** — asks the Neon client abstraction for a disposable child branch.
6. **Read-only audit** — runs a fixed parameterized query and an allowlisted dbt test selector through injected adapters.
7. **Post-validation** — records whether read-only checks passed.
8. **Cleanup** — attempts to delete only the verified disposable branch associated with the run.
9. **Audit closure** — appends signed state-transition records and writes an execution JSON plus manifest.

The state machine enforces allowed transitions such as `CREATED -> PREFLIGHT_PASSED -> ... -> AUDIT_CLOSED`. Failures are recorded; uncertain cleanup is not silently treated as success.

**Current mode is mocked/offline only.** OIDC verifier, Neon transport, PostgreSQL connection factory, and dbt command runner are injected. Live execution flags are hard-disabled. Successful verification explicitly records `anomaly_corrected = false`: a read-only audit does not fix the anomaly.

### B. Branch-remediation workflow — candidate SQL patch control

Package: `analytics/branch_remediation/`

1. A proposed set of dbt SQL file changes is supplied; the repository does not claim Gemini automatically writes the fix.
2. **Static validation** checks target paths are in the approved dbt model directory, rejects path traversal/disallowed file types, parses SQL with SQLGlot, rejects DROP/DELETE/TRUNCATE/ALTER/GRANT, and flags suspicious masking patterns such as `COALESCE(column, 0)`, `WHERE 1=0`, or `LIMIT 0`.
3. **Patch identity** creates a unified diff and SHA-256 hash tied to the expected base commit.
4. **Branch verification** uses the Neon branch-client abstraction to prepare a disposable branch, execute a supplied workload, compare before/after DQ states, and clean up.
5. **Verdict**: execution errors fail; new regressions or masking warnings reject; unresolved/unchanged findings may be inconclusive; resolution without regressions can be verified.
6. **Human approval** requires a different person from the proposer. Approval binds to the exact patch hash; any change requires reverification.
7. **GitHub draft PR handoff** only accepts approved, hash-matched proposals. No auto-merge or force-push.

The control flow is tested with mocked transports/workloads. Live Neon branch creation/deletion, live SQL/dbt execution, and actual GitHub PR creation were not exercised. Live flags are disabled by default.

## 9. Phase 18 — security and observability

- **OIDC RS256 verifier:** validates JWT signatures against supplied RSA/JWKS keys and checks issuer, audience, subject, expiry, and related claims. The verifier exists as a standalone component; full production identity-provider and FastAPI login middleware integration is not complete.
- **RBAC:** defines least-privilege roles such as viewer, analyst, engineer, approver, and admin. A full frontend login/authentication flow is not deployed.
- **Separation of duties:** prevents the same identity from proposing and approving a remediation.
- **Signed audit log:** JSONL events contain sequence numbers, previous-event hashes, SHA-256 event hashes, key IDs, and HMAC-SHA256 signatures. A local file is not immutable WORM storage; HMAC with a shared secret is not per-user non-repudiation.
- **Structured logging and correlation IDs:** connect events belonging to one request or execution.
- **Prometheus metrics:** exposes application metrics through `/metrics`.
- **Langfuse bridge:** optional tracing integration; it requires configuration and was not live-verified in offline CI.

## 10. Frontend

Directory: `frontend/`

- **Next.js App Router + React** provide the page and component framework.
- **TypeScript** defines response shapes for incidents, evidence, analyses, investigations, and lineage graphs.
- **Tailwind CSS** provides styling.
- **React Flow (`@xyflow/react`)** renders the model dependency graph as interactive nodes and edges.
- The typed API client in `frontend/src/lib/api.ts` calls FastAPI, adds a correlation ID, applies a request timeout, and handles API errors.

The workbench contains overview, incident list/detail, investigation, lineage, and remediation-status views. The UI consumes the backend; it does not replace the analytics engines.

## 11. Deployment and CI

Docker Compose defines PostgreSQL 16, a one-shot Alembic migration service, FastAPI backend, Next.js frontend, a private Docker network, and a persistent PostgreSQL volume. Live remediation switches are set to false in the Compose backend environment.

GitHub Actions has three jobs:

1. **Backend:** ephemeral PostgreSQL 16, dependency installation, Python compilation, Alembic migrations, selected analytics/backend tests.
2. **Frontend:** locked npm install, TypeScript typecheck, Next.js production build.
3. **Containers:** Docker Compose config validation and backend/frontend image builds.

The Actions run for commit `28b5776` completed with all three jobs successful: [Run #3](https://github.com/hemanth-sai-2203/DriftMedic/actions/runs/50834549632).

CI passing proves those configured checks passed. It does not prove live Gemini, Neon, OIDC, Langfuse, or GitHub PR integrations are connected.

## 12. Important terms

| Term | Plain-English meaning |
|---|---|
| Ingestion | Reading source data and loading it while preserving its origin. |
| Provenance | Metadata explaining where a record/file came from and how it was produced. |
| dbt model | A SQL transformation managed as one node in a dependency graph. |
| Data contract | Explicit rules for valid source data and transformations. |
| DQ | Checks that data satisfies expected rules and invariants. |
| PSI | A statistical measure of how much a distribution shifted from a reference. |
| Median/MAD | Robust statistics used to detect unusual values while reducing outlier influence. |
| AST | Structured tree representation of SQL syntax produced by a parser. |
| Lineage | Upstream/downstream dependencies between models and columns. |
| Blast radius | Downstream models/columns that may be affected by a faulty upstream field. |
| RCA | Root-cause analysis: ranking possible explanations from observed evidence. |
| Orchestrator | A coordinator that runs specialised steps in a controlled order. |
| MCP | A standard protocol for exposing tools to compatible AI clients. |
| Checkpoint | A saved workflow state that can be inspected or resumed. |
| SoD | Separation of duties: proposer and approver must be different identities. |
| Idempotency | Preventing the same request/run from being carried out twice unintentionally. |
| HMAC | A keyed signature used to verify integrity/authenticity under a shared secret. |

## 13. Concrete example

Imagine the daily sales mart shows an unexpected drop in transaction-line count.

1. Phase 11 can fail a volume/reconciliation invariant if the count violates the defined contract.
2. Phase 12 can independently flag an unusual distribution or weekday KPI shift.
3. The evidence is attached to an incident in the application database.
4. Phase 13 traces the implicated source relation/column through dbt SQL and identifies downstream models/columns.
5. Phase 14 ranks candidate causes from observed DQ, anomaly, and lineage evidence.
6. LangGraph gathers the records, invokes deterministic RCA, and asks Gemini (when configured) to phrase the result. Unsupported citations are removed.
7. A candidate SQL correction, if proposed separately, must pass static validation, branch verification, human approval, and hash-bound draft-PR handoff.
8. No stage may pretend that a read-only check corrected the underlying data issue.

**DriftMedic aims to make an incident explainable, traceable, testable, and reviewable before anyone changes production data.**

## 14. Interview explanation

> “DriftMedic is a data-pipeline incident triage workbench. I built a reproducible retail analytics pipeline using PostgreSQL and dbt, then added deterministic data-quality checks, statistical anomaly monitors, and SQLGlot-based column lineage. A deterministic RCA engine combines those signals and ranks possible causes. FastAPI stores incidents and evidence, while a bounded LangGraph workflow coordinates investigation tools. Gemini is only used to summarise verified findings; it cannot change RCA scores or execute SQL. I also implemented a separate controlled remediation path with SQL validation, isolated-branch verification design, separation-of-duties approval, and draft GitHub PR handoff. External execution integrations are currently offline/mocked and disabled by default; CI validates backend migrations/tests, frontend build, and container builds.”

Remember: **LangGraph coordinates the investigation; deterministic engines produce the technical findings; MCP exposes tools; Gemini explains; Phase 17 execution/remediation is a separate safety-controlled workflow.**

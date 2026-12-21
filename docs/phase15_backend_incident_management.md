# DriftMedic — Official Phase 15: Backend and Incident Management

## 1. Overview

FastAPI + SQLAlchemy 2.x + Alembic backend under `backend/` providing persistent incident management, evidence ingestion, lifecycle state validation, chronological event history, and direct integration with the **Official Phase 13 (`analytics/lineage/`)** and **Official Phase 14 (`analytics/root_cause/rca_engine.py`)** engines.

## 2. Database Schema & Migrations

- **ORM Models (`backend/app/models/incident.py`):**
  - `incidents` — UUID PK, optional unique `external_id`, title, description, `source_pipeline`, `severity`, `priority`, `status`, timestamps.
  - `incident_evidence` — UUID PK, FK `incidents.id`, unique `(incident_id, evidence_key)`, source (`phase11_dq` / `phase12_anomaly` / `phase13_lineage`), payload JSON, provenance JSON.
  - `incident_analyses` — UUID PK, FK `incidents.id`, unique `(incident_id, version)` immutable historical RCA snapshots.
  - `incident_events` — chronological audit trail of creation, metadata updates, evidence attachments, transitions, and analyses.
- **Alembic:** `backend/alembic.ini`, `backend/alembic/env.py` (reads `DATABASE_URL` from env), `backend/alembic/versions/0001_initial_incidents.py`.

## 3. Incident Lifecycle

```text
OPEN -> INVESTIGATING | CLOSED
INVESTIGATING -> ROOT_CAUSE_IDENTIFIED | RESOLVED | CLOSED
ROOT_CAUSE_IDENTIFIED -> INVESTIGATING | RESOLVED | CLOSED
RESOLVED -> CLOSED | OPEN (reopen)
CLOSED -> OPEN (reopen)
```

## 4. REST API Endpoints (`/api/v1`)

- `GET /health/live`, `GET /health/ready`
- `POST /incidents`, `GET /incidents`, `GET /incidents/{id}`, `PATCH /incidents/{id}`, `POST /incidents/{id}/transitions`
- `POST /incidents/{id}/evidence`, `GET /incidents/{id}/evidence`
- `POST /incidents/{id}/analyze`, `GET /incidents/{id}/analyses`, `GET /incidents/{id}/analyses/{analysis_id}`
- `GET /incidents/{id}/events`

## 5. Local Startup & Testing

```powershell
# Run API locally (uses DATABASE_URL from env; defaults to local SQLite dev file)
uvicorn backend.app.main:app --host 127.0.0.1 --port 8000

# Run Alembic migrations against PostgreSQL
set DATABASE_URL=postgresql+psycopg2://...
alembic -c backend/alembic.ini upgrade head

# Run offline backend tests (in-memory SQLite)
pytest -v backend/tests/test_backend_api.py
```

## 6. Limitations & Safety Boundaries

- Offline tests use SQLite in-memory; live PostgreSQL/Neon runtime migration execution was **not** performed in Phase 15.
- Authentication/RBAC middleware is deferred to Official Phase 18 before any public deployment.
- No MCP/LangGraph, Neon branching, dbt execution, or data-changing remediation is performed by this backend.

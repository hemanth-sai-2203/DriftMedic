# DriftMedic — Official Phase 16: MCP and Agentic Investigation Workflow

## Overview

Phase 16 adds a bounded agentic investigation layer on top of the existing deterministic analytics engines (Phases 11–14) and FastAPI incident backend (Phase 15):

- **MCP Server (`analytics/investigation/mcp_server.py`)**: Official Python MCP SDK (`mcp`) with Streamable HTTP transport exposing validated, read-only / deterministic investigation tools.
- **LangGraph Workflow (`analytics/investigation/workflow.py`)**: Bounded `StateGraph` orchestration (`load_incident` → `assess_evidence` → `gather_lineage` → `run_rca` → `generate_narrative` → `validate_narrative` → `finalize`).
- **Gemini Integration (`analytics/investigation/gemini_client.py`)**: Uses installed `google.genai` SDK with timeout, retry limit, max output tokens, strict JSON response schema, and deterministic offline fallback when `GEMINI_API_KEY` is unset or fails.
- **Checkpoint Persistence (`analytics/investigation/checkpoints.py`)**: Supports `langgraph.checkpoint.postgres.PostgresSaver` via `LANGGRAPH_CHECKPOINT_DATABASE_URL` and `MemorySaver` for offline testing.
- **Backend Integration (`backend/app/api/routes.py`, `backend/app/services/investigation_service.py`)**:
  - `POST /api/v1/incidents/{incident_id}/investigate` *(returns `409` on duplicate `thread_id`)*
  - `GET /api/v1/incidents/{incident_id}/investigations`
  - `GET /api/v1/incidents/{incident_id}/investigations/{investigation_id}`
  - Migration: `backend/alembic/versions/0002_incident_investigations.py`
  - Note: Resume is supported programmatically in `analytics/investigation/workflow.py` (`resume=True` + checkpointer thread ID); a dedicated HTTP resume route is not yet wired.

## Authoritative Constraints

- **Phase 14 deterministic RCA remains authoritative** for root-cause ranking and scoring.
- **Gemini cannot** fabricate evidence, alter deterministic scores, generate remediation patches, or execute SQL/dbt.
- Every cited evidence ID is validated against the incident's actual evidence set and RCA report; unsupported IDs are stripped and recorded in `invalid_citations`.
- An investigation **never** automatically marks an incident `RESOLVED`.

## MCP Tools Exposed

1. `get_incident(incident_id)`
2. `list_incident_evidence(incident_id)`
3. `list_incident_analyses(incident_id)`
4. `get_analysis_report(incident_id, analysis_id)`
5. `build_dbt_lineage_summary()`
6. `calculate_column_blast_radius(relation_name, column_name)`
7. `run_deterministic_rca(incident_id, include_dbt_lineage=True, actor="mcp_client")`

## Configuration (`.env.example`)

- `GEMINI_API_KEY`, `GEMINI_MODEL`, `GEMINI_TIMEOUT_SECONDS`, `GEMINI_MAX_RETRIES`, `GEMINI_MAX_OUTPUT_TOKENS`
- `MCP_SERVER_HOST`, `MCP_SERVER_PORT`, `MCP_SERVER_URL`
- `LANGGRAPH_CHECKPOINT_DATABASE_URL` (PostgreSQL URI for persistent `PostgresSaver` checkpoints)
- `INVESTIGATION_MAX_ITERATIONS`, `INVESTIGATION_MAX_TOOL_CALLS`, `INVESTIGATION_MAX_DURATION_SECONDS`

## Running Locally

```powershell
# Start MCP Streamable HTTP server
python -m analytics.investigation.cli serve-mcp --host 127.0.0.1 --port 8001

# Run offline investigation tests
python -m pytest tests/test_phase16_investigation.py -v
```

## Limitations (Offline Verification)

- Live Gemini API calls were not exercised during offline testing (`DeterministicFakeAssistant` was used).
- Live PostgreSQL/Neon checkpoint persistence was not exercised during offline testing (`MemorySaver` was used; `PostgresSaver` URL validation and imports were verified).
- Live authentication/RBAC middleware remains deferred to Official Phase 18.

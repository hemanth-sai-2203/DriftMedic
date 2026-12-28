# DriftMedic — Official Phase 19: Frontend Workbench and System Integration

## Architecture (`frontend/`)
- **Framework:** Next.js 15 App Router, React 19, strict TypeScript 5.8, Tailwind CSS 3.4.
- **Lineage Visualization:** `@xyflow/react` rendering real Phase 13 SQLGlot dbt graphs from `GET /api/v1/lineage/graph`.
- **Typed API Client:** `frontend/src/lib/api.ts` with `NEXT_PUBLIC_API_BASE_URL`, `X-Correlation-ID` propagation, request timeouts, and typed error handling.

## Screens
- `/` — Overview dashboard backed by `GET /api/v1/dashboard/summary` (real counts, status/severity breakdowns, retry button, public demo banner).
- `/incidents` — Paginated, filterable incident list (page search, status & severity filters, Prev/Next pagination).
- `/incidents/[id]` — Incident detail separating Phase 11/12 evidence values, authoritative Phase 14 deterministic RCA (ranked candidates, heuristic score disclaimer, affected models, limitations), Phase 16 LangGraph investigations (tool calls, citations, stripped unsupported citations, errors, demo-safe launch button), and Phase 15 lifecycle timeline (`GET /api/v1/incidents/{id}/events`).
- `/investigations` — Bounded Phase 16 investigation workbench entry.
- `/lineage` — Interactive React Flow lineage graph with layer-based layout (`raw`/`seed` → `staging` → `intermediate` → `marts`), search filter, selected-node details, and live column blast-radius lookup (`GET /api/v1/lineage/blast-radius`).
- `/remediation` — Controlled Phase 17 lifecycle & safety gate status (explicitly discloses live flags are `False`).

## New Backend Endpoints (`backend/app/api/routes.py`)
- `GET /api/v1/dashboard/summary`
- `GET /api/v1/lineage/graph`
- `GET /api/v1/lineage/blast-radius?relation=...&column=...`

## Local Development
```powershell
# Start backend
uvicorn backend.app.main:app --reload --port 8000

# Start frontend
cd frontend
npm install
npm run dev
```

## Limitations
- Live OIDC login UI / BFF session cookies, live Neon branch verification, live Gemini, and live GitHub PR creation were not exercised offline.
- Frontend calls the backend without hardcoded mock metrics; start FastAPI locally to view live incident counts and the dbt lineage graph.

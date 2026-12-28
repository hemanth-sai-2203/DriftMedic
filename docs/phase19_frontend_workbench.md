# DriftMedic — Official Phase 19: Core Product Experience & Frontend Workbench

## 1. Product Direction & Scope

DriftMedic is built as a **portfolio-grade, single-team data observability and incident investigation platform**.

- **Explicitly deferred:** OIDC login UI, enterprise identity-provider integration, multi-tenant SaaS, and multi-user account management.
- **Security preserved:** Absence of a frontend login UI does **not** weaken backend authentication. Mode B private remediation routes (`/api/v1/remediation/*`) continue to require RS256 OIDC Bearer JWTs, least-privilege RBAC permissions, separation of duties (`proposer != approver`), clean branch teardown, and exact SHA-256 patch-hash binding. No fake login is exposed in the frontend.

---

## 2. Final Frontend Route Inventory (`frontend/src/app/`)

Framework: **Next.js 15 App Router, React 19, strict TypeScript 5.8, Tailwind CSS 3.4, `@xyflow/react`**.

| Route | Purpose | Backend API Integrations | Public Demo Behavior |
|---|---|---|---|
| `/` | Overview dashboard: live counts, status/severity breakdowns, seeded reference card, quick links | `GET /health/live`, `GET /api/v1/dashboard/summary` | Read-only; distinguishes `Backend unreachable` from `Backend online · database unavailable` |
| `/lab` | Interactive Lab executing 6 allowlisted synthetic scenarios (`F01`, `F06`, `F08`, `F10`, `F13`, `C02`) with Baseline vs. Observed comparison & `?run=` URL retrieval | `GET /api/v1/demo/scenarios`, `POST /api/v1/demo/runs`, `GET /api/v1/demo/runs/{run_id}` | Flag-gated (`PUBLIC_DEMO_MODE=true` + `PUBLIC_INTERACTIVE_LAB_ENABLED=true`); ephemeral in-memory cache |
| `/incidents` | Paginated, filterable list of persisted & seeded incidents (`SEEDED` badge for `demo-inc-*`) | `GET /api/v1/incidents` | Read-only; explicitly separates persisted incidents from ephemeral `/lab` runs |
| `/incidents/[id]` | Incident detail: Evidence, authoritative Phase 14 RCA, Phase 16 investigations, lifecycle timeline, lineage deep links, graceful `404` & retry | `GET /api/v1/incidents/{id}`, `/evidence`, `/analyses`, `/investigations`, `/events`, `POST /investigate` | `Run Investigation` disabled in demo mode (and blocked server-side with `403`) |
| `/investigations` | Phase 16 LangGraph execution flow, 7 allowlisted tools, in-process vs. MCP server distinction, Gemini narrative-only role | Navigates to `/incidents` *(no global feed endpoint)* | Read-only architecture reference |
| `/lineage` | Interactive React Flow graph of real Phase 13 SQLGlot dbt models (`16 relations, 20 edges, 176 columns`), `?relation=&column=` deep links, column blast radius, loading & retry | `GET /api/v1/lineage/graph`, `GET /api/v1/lineage/blast-radius` | Read-only (no DB execution required) |
| `/remediation` | Controlled Phase 17 lifecycle cards, full Mode B state machine reference, stateless SQLGlot AST patch validator (clears stale state on edit/sample switch) | `POST /api/v1/demo/validate-patch` | Validator flag-gated; private `/api/v1/remediation/*` stays hidden & returns `403` |
| `/evaluation` | Traceable offline benchmark evidence, 9 DQ groups, Live vs. Offline vs. Deferred capability matrix, recorded test counts | Static verified artifact summary | Read-only; honest statistical-monitor vs. ML disclosure |

Shared shell: [AppShell.tsx](../frontend/src/components/AppShell.tsx) decouples `/health/live` reachability from `/api/v1/dashboard/summary` and `/api/v1/demo/scenarios`, displaying `backend unreachable`, `backend online · DB unavailable`, `backend online · writable`, `public demo · Lab enabled`, or `public demo · Lab disabled`.

---

## 3. Core User Journey

1. Open **`/`** → inspect system reachability, operating mode, and real incident/analysis counts.
2. Navigate to **`/lab`** → run an allowlisted synthetic scenario (`F01/F06/F08/F10/F13/C02`), inspect Baseline vs. Observed deltas, Phase 11 rules, Phase 12 monitors, and Phase 14 RCA candidates.
3. Click **`Explore in Lineage`** → lands on **`/lineage?relation=...&column=...`** with matching node highlighted and blast radius computed.
4. Open **`/incidents`** → open persisted/seeded incident **`demo-inc-price-scale-001`** at **`/incidents/[id]`** → review evidence, authoritative RCA, investigations, and lifecycle timeline; jump straight to **`/lineage?relation=...&column=...`** from any scoped evidence item or back to `/incidents`.
5. Open **`/remediation`** → validate candidate dbt SQL statelessly (AST, destructive SQL, masking detection, SHA-256 hash) and review the Mode B remediation state machine (`PROPOSED` → `PR_CREATED`, including `CLEANUP_FAILED` and `HANDOFF_FAILED`).
6. Open **`/evaluation`** → review traceable verified counts and the honest Live vs. Offline vs. Deferred matrix.

---

## 4. Security Boundaries

- **Public Demo Mode (`PUBLIC_DEMO_MODE=true`):** Blocks all mutating API requests with `403` except the 4 exact Interactive Lab routes when `PUBLIC_INTERACTIVE_LAB_ENABLED=true`.
- **Private Remediation Mode B (`/api/v1/remediation/*`):** Returns `403` in public demo mode or when `REMEDIATION_PRIVATE_API_ENABLED=false`; requires valid RS256 OIDC JWT, RBAC permission, SoD, exact `patch_hash` match, and clean Neon branch teardown.
- **No fake authentication:** No mock login or client-supplied role/approver fields exist in the UI or API schemas.
- **Live flags unchanged:** `render.yaml` keeps `PUBLIC_INTERACTIVE_LAB_ENABLED="false"`, `BRANCH_VERIFICATION_LIVE_ENABLED="False"`, and `GITHUB_PR_LIVE_ENABLED="False"`.

---

## 5. Verification Status (Honest Distinction)

- **Locally verified (automated build & API):**
  - `npm --prefix frontend run typecheck` and `npm --prefix frontend run build` compile all 10 Next.js routes cleanly (exact run recorded in commit report).
  - Local SQLite (`driftmedic_local.db`) migrated through Alembic `0003_branch_remediation` and seeded with `demo-inc-price-scale-001`; all core read endpoints return `200`.
  - Backend suites: `tests/` `216/216` passed, `backend/tests/` `42/42` passed (including `test_cors_500.py`, `test_interactive_lab.py` deterministic clock, `test_phase17_remediation_api.py`, `test_phase17_workload_executor.py`).
- **Previously verified in live local browser (Stage 2.5):** All 6 `/lab` scenarios, reload persistence, invalid/missing IDs, patch validator, lineage graph/blast radius, and mobile `390×844` layout. **Note:** Automated Playwright/Cypress browser E2E is **not** installed in this repository; Phase 19's incremental UI edits were verified via TypeScript typecheck, Next.js production build, and live FastAPI `TestClient` journey verification — not re-clicked in a browser session during this milestone.
- **Not yet live-verified:** Live Vercel ↔ Render connectivity (`NEXT_PUBLIC_API_BASE_URL` / `CORS_ALLOWED_ORIGINS`), live public `/lab` once `PUBLIC_INTERACTIVE_LAB_ENABLED` is turned on, and private staging Phase 17 Neon/dbt/GitHub/OIDC integrations.

---

## 6. Deferred Features & Known Limitations

- **OIDC Login UI / BFF sessions** (explicitly deferred; backend OIDC/RBAC remains enforced).
- **Global `GET /api/v1/investigations` feed endpoint** (`/investigations` links users to `/incidents` honestly instead of inventing an endpoint).
- **Automated browser E2E suite (Playwright/Cypress)** (not added to keep dependencies minimal).

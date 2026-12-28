# DriftMedic — Deployment Guide (Vercel + Render + Neon + Private Staging Worker)

This guide distinguishes **three strictly separated environments**:

1. **Local Development** — SQLite (`driftmedic_local.db`) or Docker Compose (`postgres:16-alpine`), all live remediation flags `false`.
2. **Public Portfolio Demo** — Vercel (`frontend/`) + Render free tier (`backend/Dockerfile`) + dedicated Neon demo database, `PUBLIC_DEMO_MODE=true`.
3. **Private Staging Worker (Phase 17)** — Dedicated worker image (`backend/Dockerfile.staging-worker`) with `dbt-core`/`dbt-postgres`, isolated from public Render, behind RS256 OIDC + RBAC.

> **Security rule:** Never document or embed real credentials. Never point the public demo at a development or production database. Never enable live remediation flags on Render.

---

## 1. Architecture & Service Responsibilities

| Service | Host | Image / Root | Responsibility |
|---|---|---|---|
| **Frontend Workbench** | Vercel | `frontend/` (Next.js 15) | Overview, Interactive Lab, Incidents, Investigations, Lineage (`@xyflow/react`), Patch Validator, Evaluation |
| **Public API Backend** | Render | Repo root, `backend/Dockerfile` | Read-only core API, health probes, SQLGlot lineage, and flag-gated synthetic `/api/v1/demo/*` |
| **Application Database** | Neon PostgreSQL | Separate demo DB | Stores incidents, evidence, RCA analyses, investigations, events, and Mode B tables (`0001–0003`) |
| **Private Staging Worker** | Private host *(not Render)* | `backend/Dockerfile.staging-worker` | Houses `dbt-core==1.9.11` + `dbt-postgres==1.9.1` for future live Phase 17 branch verification |

---

## 2. Neon PostgreSQL Configuration

1. Create a **dedicated** application database (separate from any analytics warehouse or production database).
2. Rotate any credential that has ever appeared in logs, screenshots, or chat history.
3. Run Alembic migrations using the **direct (unpooled)** connection string:
   ```bash
   # Bash / macOS / Linux
   export DATABASE_URL="postgresql://USER:PASSWORD@HOST/DB?sslmode=require"
   alembic -c backend/alembic.ini upgrade head
   ```
   ```powershell
   # Windows PowerShell
   $env:DATABASE_URL="postgresql://USER:PASSWORD@HOST/DB?sslmode=require"
   alembic -c backend/alembic.ini upgrade head
   ```
4. Seed the single synthetic portfolio reference incident (idempotent — never drops or truncates tables):
   ```powershell
   python -m backend.scripts.seed_demo
   ```
5. Use the **pooled** Neon connection string as `DATABASE_URL` in Render runtime configuration.

---

## 3. Render Backend Configuration (Public Demo)

Use [render.yaml](../render.yaml) (Docker context `.`, Dockerfile `./backend/Dockerfile`, health check `/health/live`).

| Variable | Value | Notes |
|---|---|---|
| `APP_ENV` | `production` | Requires explicit nonblank `DATABASE_URL` at startup. |
| `PUBLIC_DEMO_MODE` | `true` | Blocks every `POST`/`PUT`/`PATCH`/`DELETE` with HTTP `403`. |
| `PUBLIC_INTERACTIVE_LAB_ENABLED` | `false` *(enable only after verification)* | When `true` with `PUBLIC_DEMO_MODE=true`, exempts only the 4 exact synthetic `/api/v1/demo/*` routes. |
| `DATABASE_URL` | `<Neon pooled URI>` | Synced secret on Render dashboard. |
| `CORS_ALLOWED_ORIGINS` | `https://<your-vercel-domain>.vercel.app` | Exact origin (no trailing slash). CORS is not authentication. |
| `BRANCH_VERIFICATION_LIVE_ENABLED` | `False` | Must remain `False` on public Render. |
| `GITHUB_PR_LIVE_ENABLED` | `False` | Must remain `False` on public Render. |
| `REMEDIATION_PRIVATE_API_ENABLED` | `false` | Startup raises `ConfigurationError` if enabled with `PUBLIC_DEMO_MODE=true`. |
| `LANGFUSE_ENABLED` | `false` | Optional telemetry disabled by default. |

- **Cold starts:** Render free services may take ~1 minute to wake after inactivity; the frontend uses a `90s` request timeout.
- **Health endpoints:**
  - `GET /health/live` — process liveness (independent of database).
  - `GET /health/ready` — verifies active database connectivity.
  - `GET /metrics` — disabled in `APP_ENV=production` unless `METRICS_AUTH_TOKEN` is set (constant-time Bearer check).

---

## 4. Vercel Frontend Configuration

Import the repository in Vercel:

- **Root Directory:** `frontend`
- **Framework Preset:** Next.js
- **Install Command:** `npm ci`
- **Build Command:** `npm run build`
- **Environment Variable:** `NEXT_PUBLIC_API_BASE_URL=https://<your-render-service>.onrender.com/api/v1`

After Vercel assigns your domain, copy that exact origin (e.g. `https://driftmedic.vercel.app`) into Render's `CORS_ALLOWED_ORIGINS` and trigger a redeploy.

---

## 5. Private Staging Worker Architecture

See [staging_worker_setup.md](staging_worker_setup.md) for the complete env var contract.

- Built from [backend/Dockerfile.staging-worker](../backend/Dockerfile.staging-worker) and [backend/requirements-staging-worker.txt](../backend/requirements-staging-worker.txt).
- Keeps `backend/Dockerfile` lean (no `dbt-core`/`dbt-postgres` in public Render).
- Verifies `dbt --version` at image build time; runs as non-root `driftmedic` user; embeds zero credentials.
- All live remediation flags remain `false` by default and fail closed.

---

## 6. Deployment & Rollback Procedure

### Deploy
1. Verify GitHub Actions (`backend` PG 16 migrations + tests, `frontend` typecheck/build, `containers` all 3 images).
2. Confirm Neon schema is at `0003_branch_remediation (head)`.
3. Deploy Render backend and probe `GET /health/live` and `GET /health/ready`.
4. Deploy Vercel frontend with `NEXT_PUBLIC_API_BASE_URL`.
5. Confirm Render `CORS_ALLOWED_ORIGINS` matches Vercel origin exactly.
6. Verify `/`, `/incidents`, `/lineage`, `/remediation`, `/evaluation` load with zero CORS errors.

### Rollback
- **Render:** Roll back to the previous healthy deploy in the Render dashboard.
- **Vercel:** Promote the previous production deployment in Vercel Deployments.
- **Database:** Only run `alembic downgrade` after confirming backup/snapshot; prefer forward-compatible migrations.
- **Emergency stop for Interactive Lab:** Set `PUBLIC_INTERACTIVE_LAB_ENABLED=false` on Render and redeploy.

---

## 7. Troubleshooting Backend Connectivity

| Symptom | Likely Cause | Check |
|---|---|---|
| Sidebar: `backend unreachable` | Render cold start, wrong `NEXT_PUBLIC_API_BASE_URL`, or network error | Open `<render-url>/health/live` directly in browser; confirm trailing `/api/v1` on frontend env var. |
| Sidebar: `backend online · DB unavailable` | `DATABASE_URL` wrong/rotated or migrations missing | Check `<render-url>/health/ready` and Render logs; run `alembic current`. |
| Browser `Failed to fetch` / CORS error | Missing/mismatched `CORS_ALLOWED_ORIGINS` | Confirm exact `https://...` origin with no trailing slash; redeploy Render. |
| `/lab` returns HTTP `403` | `PUBLIC_INTERACTIVE_LAB_ENABLED` is `false` | Expected safe default until explicitly enabled on public demo. |
| `/api/v1/remediation/*` returns HTTP `403` | Mode B disabled or `PUBLIC_DEMO_MODE=true` | Expected by design; private endpoints never run in public demo mode. |

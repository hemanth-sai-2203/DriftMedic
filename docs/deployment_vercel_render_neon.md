# DriftMedic — Free-Tier Deployment Guide (Vercel + Render + Neon)

This guide covers deploying DriftMedic as a **read-only public portfolio demo** (`PUBLIC_DEMO_MODE=true`) using free tiers:

- **Database:** Neon PostgreSQL
- **Backend:** Render (Docker web service using `backend/Dockerfile`)
- **Frontend:** Vercel (Next.js App Router with `frontend/` root)

## 1. Neon PostgreSQL

1. Create or choose an application database (keep it separate from any analytics warehouse database).
2. Copy both connection strings:
   - **Direct (unpooled) connection string** → used once for running Alembic migrations:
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
   - **Pooled connection string** → used as `DATABASE_URL` in Render for normal runtime requests.
3. Optional: seed one synthetic portfolio incident (idempotent, never drops/truncates tables):
   ```bash
   # Bash / macOS / Linux
   python -m backend.scripts.seed_demo
   ```
   ```powershell
   # Windows PowerShell (with $env:DATABASE_URL set above)
   python -m backend.scripts.seed_demo
   ```

## 2. Render (FastAPI Backend)

Use [render.yaml](../render.yaml) or configure a **Web Service** manually:

- **Runtime:** Docker
- **Docker Context:** `.` (repository root — required so `backend/` can import `analytics/`)
- **Dockerfile Path:** `./backend/Dockerfile`
- **Health Check Path:** `/health/live`
- **Environment Variables:**
  - `APP_ENV=production`
  - `PUBLIC_DEMO_MODE=true` *(blocks all `POST`/`PUT`/`PATCH`/`DELETE` requests server-side with `403`)*
  - `DATABASE_URL=<Neon pooled connection string>`
  - `CORS_ALLOWED_ORIGINS=https://<your-vercel-domain>.vercel.app`
  - `BRANCH_VERIFICATION_LIVE_ENABLED=False`
  - `GITHUB_PR_LIVE_ENABLED=False`
  - `LANGFUSE_ENABLED=false`

The public demo permits anonymous `GET` requests and rejects every HTTP `POST`, `PUT`, `PATCH`, and `DELETE` request. Point it only at a separate demo database containing intentionally public synthetic demonstration records. Never reuse a development or production database. CORS is a browser cross-origin policy, not authentication; it does not stop direct HTTP clients from requesting public endpoints. Keep branch execution, remediation, and GitHub PR creation disabled.

When `APP_ENV=production`, the backend requires a nonblank, explicitly configured `DATABASE_URL` during settings initialization. It fails startup with a generic configuration message when the variable is missing or blank; it does not print the configured URL. Development retains the local SQLite default.

Note: Render free services can take approximately one minute to wake after inactivity. The frontend API client uses a `90s` request timeout to tolerate cold starts.

## 3. Vercel (Next.js Frontend)

Import the GitHub repository in Vercel and configure:

- **Root Directory:** `frontend`
- **Framework Preset:** Next.js
- **Install Command:** `npm ci`
- **Build Command:** `npm run build`
- **Environment Variable:**
  - `NEXT_PUBLIC_API_BASE_URL=https://<your-render-service>.onrender.com/api/v1`

After Vercel assigns your domain, set that exact origin in Render's `CORS_ALLOWED_ORIGINS`.

## Limitations

- `PUBLIC_DEMO_MODE=true` disables all write API operations (including creating incidents and launching persisted investigations).
- Live Neon branch creation, Gemini calls, Langfuse tracing, OIDC login, and GitHub PR creation remain disabled/unconfigured.

# DriftMedic — Release Readiness Checklist

Use this checklist before merging `feat/wave1-wave2-integration` into `main` or promoting any public demo update. Items marked **`[OWNER]`** require cloud dashboard, credential, or manual approval access.

---

## 1. Local Environment & Automated Tests
- [x] Branch clean & isolated on `feat/wave1-wave2-integration` (`main` untouched at `94008e6`)
- [x] Local SQLite (`driftmedic_local.db`) migrated `0001 → 0002 → 0003` and seeded with `demo-inc-price-scale-001`
- [x] `.gitignore` excludes `*.db`, `*.db.bak`, `.env`, `.env.*`
- [x] General analytics/pipeline suite: `python -m pytest tests/ -q` (`216/216` passed, exit `0`)
- [x] Backend suite: `python -m pytest backend/tests -q` (`42/42` passed, exit `0`)
- [x] Interactive Lab deterministic clock test: `test_interactive_lab.py` (`15/15` passed, exit `0`)
- [x] Phase 19 API journey & `403` security boundaries verified (`PHASE19_JOURNEY_ALL_OK`)
- [x] Frontend `npm --prefix frontend run typecheck` (`tsc --noEmit`, exit `0`)
- [x] Frontend `npm --prefix frontend run build` (`next build`, 10/10 routes, exit `0`)
- [x] `git diff --check` clean (zero whitespace errors)
- [ ] **`[OWNER]`** Decide keep/remove for unreferenced root file `img1.png`

## 2. CI Workflow, PostgreSQL 16 & Containers
- [x] `.github/workflows/ci.yml` covers Phases 9–12, Stage 1–3, Phase 17 API + executor, CORS 500, and engineering regressions
- [x] CI YAML syntax validated (`backend`, `frontend`, `containers`)
- [x] Alembic `0003_branch_remediation` statically reviewed & verified on SQLite
- [x] Dedicated staging worker (`backend/Dockerfile.staging-worker`, `dbt-core==1.9.11`, `dbt-postgres==1.9.1`) separated from lean public `backend/Dockerfile`
- [ ] **`[OWNER]`** Push `feat/wave1-wave2-integration` / merge to `main` to trigger GitHub Actions
- [ ] Verify GitHub Actions `backend` job passes **PostgreSQL 16** `upgrade head → downgrade 0002 → upgrade head` + full 32-file test suite
- [ ] Verify GitHub Actions `frontend` job passes `npm ci`, `typecheck`, `build`
- [ ] Verify GitHub Actions `containers` job passes `docker compose config --quiet` + all 3 builds (`backend`, `staging-worker`, `frontend`)

## 3. Cloud Credentials, Render & Vercel
- [ ] **`[OWNER]`** Rotate previously exposed Neon app-branch `neondb_owner` password
- [ ] **`[OWNER]`** Update Render `DATABASE_URL` with rotated **pooled** Neon connection string
- [ ] **`[OWNER]`** Confirm Vercel `NEXT_PUBLIC_API_BASE_URL` points to `https://<render-service>.onrender.com/api/v1`
- [ ] **`[OWNER]`** Confirm Render `CORS_ALLOWED_ORIGINS` matches exact Vercel origin (no trailing slash)
- [ ] **`[OWNER]`** Verify `<render-url>/health/live` and `<render-url>/health/ready` return HTTP `200`
- [ ] **`[OWNER]`** Decide when to flip `PUBLIC_INTERACTIVE_LAB_ENABLED="true"` on Render (after live verification)

## 4. Security & Safety Gates
- [x] Secret scan across 71 changed/untracked files: `0` real credentials exposed
- [x] Public demo mode blocks all mutating routes (`403`) except exact 4 Interactive Lab routes when lab flag is enabled
- [x] `render.yaml` keeps `BRANCH_VERIFICATION_LIVE_ENABLED="False"`, `GITHUB_PR_LIVE_ENABLED="False"`, `PUBLIC_INTERACTIVE_LAB_ENABLED="false"`, `LANGFUSE_ENABLED="false"`
- [x] Private `/api/v1/remediation/*` enforces RS256 OIDC, RBAC, SoD, clean teardown, and patch-hash binding
- [x] No fake login UI exposed; OIDC frontend login explicitly deferred
- [ ] **`[OWNER]`** Confirm rollback targets in Render & Vercel dashboards before promoting release
- [ ] *(Future private staging only)* Run live Neon disposable child-branch + `dbt` + GitHub draft PR smoke tests using rotated credentials

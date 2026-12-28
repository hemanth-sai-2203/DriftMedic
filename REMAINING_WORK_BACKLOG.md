# DriftMedic — Remaining Work Backlog

Consolidated, deduplicated backlog derived from [PROJECT_AUDIT_REPORT.md](PROJECT_AUDIT_REPORT.md). Completed offline work is excluded unless additional live or CI verification is genuinely required.

---

## A. Critical Blockers

| ID | Task | Why Critical | Priority | Verification |
|---|---|---|---|---|
| **A1** | Rotate compromised Neon app-branch `neondb_owner` password & update Render `DATABASE_URL` | Password appeared in earlier history/screenshots; must be treated as leaked. | **P0** | Old credential fails; Render `/health/ready` returns `200`. |
| **A2** | Fix live Vercel ↔ Render connectivity (`NEXT_PUBLIC_API_BASE_URL` + Render `CORS_ALLOWED_ORIGINS`) | Live Vercel Overview previously showed `Backend unavailable — Failed to fetch`. | **P0** | Live Vercel `/` & `/lab` receive real HTTP `200` responses without CORS errors. |
| **A3** | Add `dbt-core` / `dbt-postgres` (or dedicated staging worker Dockerfile) for live Phase 17 workload execution | `PostgresDbtWorkloadExecutor` invokes `dbt compile/run/test`, but neither package is in `backend/requirements.txt` or `backend/Dockerfile`. | **P1** | Container image runs `dbt --version` cleanly; offline unit tests still pass. |

## B. Core Feature Development

| ID | Task | Notes | Priority | Verification |
|---|---|---|---|---|
| **B1** | Add frontend OIDC login/session flow (BFF or PKCE) for Mode B private remediation UI | Required only when exposing Mode B Phase 17 routes in a browser. | **P2** | Authenticated user can propose/verify/approve; unauthenticated redirected. |
| **B2** | Add optional HTTP `POST /api/v1/incidents/{id}/investigations/{inv_id}/resume` endpoint | Programmatic resume exists in LangGraph workflow; HTTP route is not wired yet. | **P3** | Offline pytest test covering resume from checkpoint. |
| **B3** | Add global `GET /api/v1/investigations` feed endpoint (optional UX) | `/investigations` page currently notes lack of a global feed endpoint. | **P3** | API test + UI loads recent investigations across incidents. |

## C. Integration & Compatibility

| ID | Task | Notes | Priority | Verification |
|---|---|---|---|---|
| **C1** | Verify Alembic migration `0003_branch_remediation` on **PostgreSQL 16** (not just SQLite) | `0003` has only been tested on disposable SQLite so far. | **P1** | Ephemeral PG 16 upgrade/downgrade/upgrade succeeds in GitHub Actions. |
| **C2** | Migrate & seed local `driftmedic_local.db` (`0001–0003` + `seed_demo`) | Resolves local `no such table: incidents` observed in Stage 2.5 browser audit. | **P1** | Local `/incidents` shows `demo-inc-price-scale-001`; sidebar shows healthy state. |
| **C3** | Private staging live smoke test: real Neon disposable child branch + `psycopg` probe + `dbt` + cleanup | Exercises `NeonHttpxTransport` and `PostgresDbtWorkloadExecutor` end-to-end against real services. | **P1** | Child branch created from `dev`, `dbt compile/run/test` executes, branch deleted, zero orphans. |
| **C4** | Private staging live smoke test: real GitHub draft PR handoff | Exercises `GitHubHttpxTransport` on a non-production test branch/repo. | **P2** | Draft PR created, base SHA verified, idempotency verified, never auto-merged. |
| **C5** | Live OIDC IdP integration test (JWKS fetch + real JWT rotation) | Replaces generated RSA test keys in staging. | **P2** | Real IdP token accepted; wrong aud/iss/exp rejected; rotated `kid` refreshes cleanly. |
| **C6** | Optional live Gemini API smoke test (`GEMINI_API_KEY`) | Validates `GoogleGenAIAssistant` response schema and citation stripping on real API. | **P3** | Narrative generated, invalid citations stripped, deterministic fallback still works. |
| **C7** | Optional live Langfuse tracing smoke test (`LANGFUSE_ENABLED=true`) | Optional telemetry bridge; keep fail-safe when off. | **P3** | Trace logged with redacted metadata; failure does not break investigation flow. |

## D. Security Improvements

| ID | Task | Notes | Priority | Verification |
|---|---|---|---|---|
| **D1** | Clean stray untracked files (`"tatus --short"`) & decide on `img1.png` before committing | Prevents committing junk/unintended assets. | **P1** | `git status` contains only intended files. |
| **D2** | Document / plan remote WORM immutable audit sink & KMS key rotation (future infra) | Current SHA-256 hash chain is tamper-evident app-level logging, not WORM storage. | **P3** | Architecture note updated (already disclosed in docs). |
| **D3** | Replace process-local rate limiter in `demo_limits.py` only if scaling >1 replica | Single-replica Render free tier works with process-local sliding window. | **P3** | N/A until multi-replica deployment. |

## E. Testing & Validation

| ID | Task | Notes | Priority | Verification |
|---|---|---|---|---|
| **E1** | Update `.github/workflows/ci.yml` to run all new Stage 1–3 tests + Phase 9–12 suites | Missing `test_interactive_lab.py`, `test_cors_500.py`, `test_phase17_remediation_api.py`, `test_phase17_workload_executor.py`, and Phase 9–12 tests. | **P1** | GitHub Actions `backend`, `frontend`, and `containers` jobs all green. |
| **E2** | Run full `tests/` suite (216 tests) in one fresh run | Collected cleanly (`216`), not executed together post-Stage 3. | **P1** | `python -m pytest tests/ -q` exits `0`. |
| **E3** | Re-verify Stage 2.5 browser fixes locally after migrating SQLite (`C2`) | Confirms `AppShell` status, `F06 → F08` race fix, `/remediation` state clear, `/incidents`. | **P1** | All 4 checks pass in browser with zero console errors. |
| **E4** | Deflake `test_rate_limit_and_payload_size` (injectable clock instead of wall-clock 60s window) | Avoids occasional timing flake during heavy parallel test suites. | **P2** | Passes deterministically under load. |

## F. Deployment & Production Readiness

| ID | Task | Notes | Priority | Verification |
|---|---|---|---|---|
| **F1** | Commit & push reviewed uncommitted Stage 1–3 + executor changes in clean logical commits | 42 modified + 26 untracked files currently uncommitted on `main`. | **P1** | Clean working tree; GitHub Actions triggered and passing. |
| **F2** | Verify Docker builds & `docker compose config` in CI (Docker CLI absent locally) | Required because `backend/Dockerfile` and `frontend/Dockerfile` changed. | **P1** | CI `containers` job succeeds green. |
| **F3** | Enable `PUBLIC_INTERACTIVE_LAB_ENABLED="true"` on Render (after `A1`, `A2`, `E1`, `F1`) | Unlocks live portfolio Interactive Lab for recruiters safely in public demo mode. | **P1** | Live public `/lab` runs `F01/F06/F08/F10/F13/C02` while blocking all non-lab writes (`403`). |

## G. Documentation & Polish

| ID | Task | Notes | Priority | Verification |
|---|---|---|---|---|
| **G1** | Portfolio `README.md` overhaul: live URL, 3-minute recruiter walkthrough, 3–4 screenshots, Live vs. Mocked vs. Deferred matrix | Keeps claims accurate (e.g., statistical monitors vs. ML, mock vs. live Phase 17). | **P2** | Reviewer understands value & honesty limits in <2 minutes. |
| **G2** | Update `docs/phase17_branch_verified_remediation.md` to reflect bound `PostgresDbtWorkloadExecutor` | Doc Section 7 still says `_default_workload_executor` is not yet wired. | **P2** | Doc matches current code state accurately. |

**Total unique remaining tasks:** **25** (`A`: 3, `B`: 3, `C`: 7, `D`: 3, `E`: 4, `F`: 3, `G`: 2) — **11** are P0/P1 critical/high-priority and **14** are P2/P3 optional/enhancement/polish.

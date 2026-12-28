# DriftMedic — Dependency & Parallel Execution Roadmap

Derived from [PROJECT_AUDIT_REPORT.md](PROJECT_AUDIT_REPORT.md) and [REMAINING_WORK_BACKLOG.md](REMAINING_WORK_BACKLOG.md).

---

## 1. Workstream Parallelization Map

Tasks are grouped so independent streams can execute **concurrently without merge conflicts**:

| Stream | Tasks | Can Run in Parallel With | Owner Type |
|---|---|---|---|
| **Stream 1 — Cloud Ops & Live Demo** | `A1` (rotate Neon password) → `A2` (Vercel/Render URL & CORS) → `F3` (enable `PUBLIC_INTERACTIVE_LAB_ENABLED`) | Streams 2, 3, 4 | Project owner (cloud dashboards) |
| **Stream 2 — Repo, CI & Quality Gate** | `D1` (clean root files) + `E2` (run 216 `tests/`) + `E1` (update `ci.yml`) + `E4` (deflake rate-limit test) → `F1` (logical commits/push) → `C1` (PG 16 migration `0003` in CI) + `F2` (Docker build in CI) | Stream 1, Stream 4 | Engineering / coding agent |
| **Stream 3 — Local Runtime Verification** | `C2` (migrate/seed local SQLite) → `E3` (re-verify Stage 2.5 browser fixes) | Streams 1, 2, 4 | Owner or local browser check |
| **Stream 4 — Docs & Portfolio Polish** | `G2` (update Phase 17 doc for executor binding) + `G1` (README overhaul, screenshots once `F3` live) | Streams 1, 2, 3 | Engineering / owner |
| **Stream 5 — Private Staging Live Validation (Phase 17)** | `A3` (add `dbt-core`/`dbt-postgres` to staging worker image) → `C3` (live Neon child branch + dbt) → `C4` (live GitHub draft PR) + `C5` (live OIDC IdP) | Independent of public demo (`F3`) | Private staging only |
| **Stream 6 — Optional Future Enhancements** | `B1` (Mode B auth UI), `B2` (HTTP resume route), `B3` (global investigations feed), `C6` (live Gemini), `C7` (live Langfuse), `D2` (WORM/KMS), `D3` (distributed rate limit) | Anytime after Wave 1 | Deferred / optional |

---

## 2. Dependency Graph

```mermaid
flowchart TD
    A1["A1: Rotate Neon password"] --> A2["A2: Fix Vercel & Render CORS/URL"]
    A2 --> F3["F3: Enable live Interactive Lab"]

    D1["D1: Clean stray files"] --> F1["F1: Logical commits & push"]
    E1["E1: Update ci.yml"] --> F1
    E2["E2: Run full tests/ (216)"] --> F1
    F1 --> C1["C1: PG 16 migration 0003 (CI)"]
    F1 --> F2["F2: Docker builds (CI)"]
    C1 --> F3

    C2["C2: Migrate local SQLite"] --> E3["E3: Re-verify browser fixes"]
    G2["G2: Update Phase 17 doc"] --> F1
    F3 --> G1["G1: Final README overhaul"]

    A3["A3: Add dbt to staging worker image"] --> C3["C3: Live Neon + dbt smoke test"]
    C1 --> C3
    C3 --> C4["C4: Live GitHub draft PR test"]
    C5["C5: Live OIDC IdP test"] --> C3
```

---

## 3. Recommended Execution Order (Waves)

### Wave 1 — Stabilize, Secure & Ship Public Demo *(Highest ROI)*
Run these **in parallel**:
1. **`A1` + `A2`** *(Owner, ~15 min)*: Rotate compromised Neon app-branch password, update Render `DATABASE_URL`, confirm Vercel `NEXT_PUBLIC_API_BASE_URL` and Render `CORS_ALLOWED_ORIGINS`.
2. **`E1` + `E2` + `G2` + `D1`** *(Engineering, ~20 min)*: Update `.github/workflows/ci.yml` to cover all Stage 1–3 + Phase 9–12 tests, run full 216-test `tests/` suite, update `docs/phase17_branch_verified_remediation.md` with the newly bound executor, and remove stray `"tatus --short"`.
3. **`C2` → `E3`** *(Local, ~10 min)*: Migrate & seed local `driftmedic_local.db`, then re-verify the Stage 2.5 browser fixes.

### Wave 2 — Commit, Verify CI & Launch Live Lab
4. **`F1`**: Commit reviewed changes in clean logical commits and push to `main`.
5. **`C1` + `F2`**: Confirm GitHub Actions passes `backend` (including Alembic `0003` on PostgreSQL 16), `frontend` (`typecheck` + `build`), and `containers` (Docker builds + Compose validation).
6. **`F3`**: Flip `PUBLIC_INTERACTIVE_LAB_ENABLED="true"` on Render and smoke-test live Vercel `/lab`.
7. **`G1`**: Finalize portfolio `README.md` with the live URL, verified metrics, screenshots, and honest Live vs. Mocked vs. Deferred matrix.

### Wave 3 — Private Staging Live Verification (When Ready)
8. **`A3`**: Package `dbt-core` + `dbt-postgres` in a dedicated staging worker Dockerfile (or optional extra) without bloating the free-tier Render public demo image.
9. **`C5` → `C3` → `C4`**: Configure a real OIDC IdP, run live Neon disposable child-branch + `dbt compile/run/test` + cleanup test, then test draft PR handoff against a staging repo.

### Wave 4 — Optional Enhancements
- `B1`, `B2`, `B3`, `C6`, `C7`, `D2`, `D3`, `E4` as needed.

---

## 4. Final Testing & Deployment Checklist

- [ ] Compromised Neon app-branch password rotated (`A1`)
- [ ] Full `tests/` (216) and `backend/tests/` (42) pass (`E2`)
- [ ] `.github/workflows/ci.yml` updated and green on GitHub Actions (`E1`, `C1`, `F2`)
- [ ] Stray `"tatus --short"` removed; `img1.png` reviewed (`D1`)
- [ ] Local SQLite migrated & Stage 2.5 browser checks passed (`C2`, `E3`)
- [ ] Live Vercel ↔ Render health & CORS verified (`A2`)
- [ ] Live public `/lab` runs all 6 allowlisted scenarios and blocks all non-lab mutations (`F3`)
- [ ] All private Phase 17 live flags remain `False` on public Render (`render.yaml`)
- [ ] `README.md` updated with live URL & Live vs. Mocked vs. Deferred matrix (`G1`)
- [ ] Staging worker image includes `dbt-core`/`dbt-postgres` before any live Phase 17 run (`A3`)

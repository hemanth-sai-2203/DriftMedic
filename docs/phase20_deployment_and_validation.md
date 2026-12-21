# DriftMedic — Official Phase 20: Deployment, CI/CD and Final Validation

## Deployment Artifacts
- [backend/Dockerfile](../backend/Dockerfile) — Python 3.12-slim, non-root `driftmedic` user, `/health/live` healthcheck, port `8000`.
- [frontend/Dockerfile](../frontend/Dockerfile) — Multi-stage Node 22-alpine, `npm ci`, Next.js `standalone` output, non-root `nextjs` user, port `3000`.
- [docker-compose.yml](../docker-compose.yml) — `postgres:16-alpine` (internal network, persistent volume, healthcheck), controlled `migrate` job (`alembic upgrade head`), `backend`, and `frontend`. All live remediation flags hardcoded `"False"`.
- [.github/workflows/ci.yml](../.github/workflows/ci.yml) — Backend (ephemeral PostgreSQL 16 service, Alembic migrations, `compileall`, pytest), Frontend (`npm ci`, `typecheck`, `build`), and Container (`docker compose config --quiet`, `docker build` backend & frontend).

## Local Verification Commands
```powershell
alembic -c backend/alembic.ini history
python -m compileall -q analytics backend
python -m pytest tests/test_lineage_parser.py tests/test_lineage_graph.py tests/test_lineage_blast_radius.py tests/test_deterministic_rca.py tests/test_phase16_investigation.py tests/test_phase17_branch_remediation.py tests/test_phase18_obs_eval_security.py backend/tests/test_backend_api.py -v
npm --prefix frontend run typecheck
npm --prefix frontend run build
```

## Known Limitations (Honest Status)
- **Docker CLI** is not installed on the local Windows workstation, so `docker build` and `docker compose config` are validated in GitHub Actions `containers` job.
- **Live external services not exercised offline:** live Neon connections and disposable branch mutations, Gemini API calls, Langfuse tracing, live OIDC IdP JWKS fetching, and GitHub PR creation.
- **All live remediation flags remain `False` by default.**

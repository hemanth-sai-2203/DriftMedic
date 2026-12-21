# DriftMedic

**Branch-Verified Data Pipeline Incident Triage and Remediation Workbench**

DriftMedic detects, investigates, diagnoses, and safely remediates both explicit pipeline failures and silent data-quality regressions in analytics pipelines built on PostgreSQL and dbt. Every candidate SQL/dbt fix is empirically verified in an isolated database branch before a human reviewer approves publication or escalates an upstream data issue.

## Core Principles

- Combine deterministic data engineering, statistical/ML anomaly detection, SQLGlot column-level lineage, and bounded agentic reasoning.
- Separate LLM reasoning from deterministic database, validation, branching, and GitHub operations.
- Never apply unverified or unapproved changes to production data or repositories.
- Treat upstream non-patch escalation as a valid outcome when downstream SQL is not the root cause.

## Planned Technology Stack

- **Backend:** Python, FastAPI, SQLAlchemy, PostgreSQL
- **Frontend:** Next.js App Router, React, TypeScript, Tailwind CSS
- **Analytics:** PostgreSQL, dbt Core, Pandas, NumPy, Scikit-learn, SQLGlot
- **Agentic AI:** LangGraph, Gemini API, Python MCP SDK, Langfuse
- **Infrastructure:** Docker, Neon, Render, Vercel, GitHub Actions

## Repository Structure

```text
DriftMedic/
├── backend/         # Python and FastAPI backend
├── frontend/        # Next.js, React, and TypeScript operator interface
├── analytics/       # Data engineering, dbt models, and anomaly detection
├── data/
│   ├── raw/         # Local raw dataset storage (gitignored)
│   └── processed/   # Local processed dataset storage (gitignored)
├── infrastructure/  # Container and deployment configuration
├── docs/            # Architecture and technical documentation
├── tests/           # Automated tests
├── .env.example     # Environment variable placeholders
├── .gitignore       # Git exclusion rules
└── README.md        # Project overview
```

## Status

Phases 12–17 are implemented and verified **offline** (`79/79` combined tests passing; Phase 18 initial offline release readiness complete). All six live-execution flags remain `False`; live Neon, PostgreSQL, dbt, external OIDC, and data-changing remediation are deferred to future versions.

- **Project Handover (Phases 12–17):** [docs/project_handover_phases_12_to_17.md](docs/project_handover_phases_12_to_17.md)
- **Deferred Enhancements Backlog:** [docs/deferred_enhancements.md](docs/deferred_enhancements.md)
- **Initial Release Guide (Offline):** [docs/phase18_initial_release_guide.md](docs/phase18_initial_release_guide.md)

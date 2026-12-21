# DriftMedic — Official Phase 17: Branch-Verified Remediation Workflow

## Overview

Phase 17 implements a controlled, human-gated, branch-verified remediation workflow in `analytics/branch_remediation/`:

- **Domain Models (`models.py`)**: `RemediationProposal`, `VerificationRun`, `ApprovalRecord`, `PullRequestHandoff`, `DQComparison`, `ProposalStatus`, `VerificationVerdict`.
- **Patch Validator (`patch_validator.py`)**: Path allowlisting (`analytics/dbt/models/*.sql`), path-traversal rejection, SQLGlot syntax parsing, destructive SQL rejection (`DROP`/`DELETE`/`TRUNCATE`/`ALTER`/`GRANT`), upstream fault-masking heuristics (`COALESCE(..., 0)`, `WHERE 1=0`, `LIMIT 0`), base commit verification, reproducible unified diff, and SHA-256 patch hashing.
- **Branch Verifier (`verifier.py`)**: Reuses existing fail-closed `analytics/execution/neon_client.py:NeonBranchClient` (`dev` parent only, production protected, `sbx_` prefix, unpooled endpoint check, TTL, identity-safe cleanup) and compares before/after DQ results without rewarding masked faults or new regressions.
- **Approval Gate (`approval_gate.py`)**: Enforces `PROPOSED → VALIDATED → ... → APPROVED → PR_CREATED`, separation of duties (`proposer_id != approver_id`), and exact patch-hash binding (any patch edit invalidates approval).
- **GitHub Draft PR Handoff (`github_handoff.py`)**: Creates draft PRs only after explicit approval with verified patch-hash binding. Never runs `git add -A`, never force-pushes, and never auto-merges.

## Safety Flags (Disabled by Default)

- `BRANCH_VERIFICATION_LIVE_ENABLED = False`
- `GITHUB_PR_LIVE_ENABLED = False`

All existing Phase 16+ execution flags remain `False`.

## Offline Limitations

- Live Neon branch creation/deletion, live PostgreSQL/dbt patch execution, and live GitHub PR creation were **not** exercised during implementation.
- Offline tests verify the full control flow using injected mock HTTP transports and simulated workloads.
- Full OIDC/RBAC middleware for backend routes remains deferred to **Official Phase 18**.

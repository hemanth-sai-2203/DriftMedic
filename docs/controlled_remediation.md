# DriftMedic — Phase 14: Controlled Remediation and Action Management

## 1. Purpose

Phase 14 extends the offline anomaly intelligence pipeline (Phases 12 and 13) with safe, deterministic, human-in-the-loop remediation management:

`Phase 12 Anomaly Detection -> Phase 13 Root-Cause & Lineage -> Remediation Recommendation -> Risk Assessment -> Human Approval -> Dry Run -> Execution Readiness -> Audit Record`

Actual live execution is hard-disabled (`ACTION_EXECUTION_ENABLED = False`). Phase 14 never connects to PostgreSQL/Neon or mutates source data.

## 2. Module Layout (`analytics/remediation/`)

| Module | Responsibility |
|---|---|
| `models.py` | Typed dataclasses, `ActionStatus`, `RiskLevel`, `Reversibility`, `ACTION_EXECUTION_ENABLED = False`. |
| `catalogue.py` | Five structured safe actions covering monitor families `M1`–`M5`. |
| `risk.py` | Conservative risk assessment (`auto_approval_allowed = False`); escalates `MEDIUM` to `HIGH` on `CRITICAL` anomalies. |
| `recommender.py` | Deterministic mapping from Phase 13 investigation reports; explicitly skips `INSUFFICIENT_DATA`, `UNKNOWN_OR_UNVERIFIED`, or empty evidence. |
| `workflow.py` | Explicit state machine with role-gated approval/rejection and full transition audit history. |
| `dry_run.py` | Offline precondition validation and impact simulation with `data_modified = False`. |
| `reports.py` | Deterministic JSON + Markdown persistence (`data/processed/remediation_plans/`, gitignored), schema validation, and comparison. |
| `cli.py` | Subcommands: `recommend`, `list`, `show`, `transition`, `approve`, `reject`, `dry-run`, `validate`, `compare`. |

## 3. State Machine

```text
PROPOSED -> PENDING_APPROVAL | CANCELLED | EXPIRED
PENDING_APPROVAL -> APPROVED | REJECTED | CANCELLED | EXPIRED
APPROVED -> DRY_RUN_COMPLETED | CANCELLED | EXPIRED
DRY_RUN_COMPLETED -> READY_FOR_EXECUTION | FAILED | CANCELLED
```

`READY_FOR_EXECUTION`, `REJECTED`, `CANCELLED`, `FAILED`, and `EXPIRED` are terminal states.

## 4. Safety Guarantees

- No approval is inferred from recommendation existence or dry-run output.
- High-risk actions (including `ACT_M3_AUDIT_PRICE_SCALE_AND_PRECISION` and any `CRITICAL`-escalated action) require `senior_data_engineer` or `data_owner`.
- Dry runs require an explicit `APPROVED` status and matching approval record.
- `data_modified` is always `False`; `execution_enabled` is always `False`.
- Output plans live under `data/processed/remediation_plans/` (already covered by `.gitignore`).

## 5. Limitations

- Live execution (SQL/dbt patch application, isolated Neon branch execution, PR creation) is intentionally out of scope for Phase 14.
- External ERP pricing feeds remain `UNAVAILABLE` in Phase 13 lineage and are surfaced in recommendation limitations.

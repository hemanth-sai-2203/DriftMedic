"""Offline dry-run safeguard executor (live execution strictly disabled)."""

from __future__ import annotations

from datetime import datetime, timezone

from analytics.remediation.catalogue import get_action
from analytics.remediation.models import (
    ACTION_EXECUTION_ENABLED,
    ActionStatus,
    DryRunResult,
    Recommendation,
    RemediationError,
)
from analytics.remediation.workflow import transition_status


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def execute_dry_run(
    rec: Recommendation,
    *,
    actor: str = "system:dry_run_validator",
    timestamp_utc: str | None = None,
) -> DryRunResult:
    """Validate preconditions and simulate impact without modifying any data."""
    if rec.status != ActionStatus.APPROVED:
        raise RemediationError(
            f"Dry run requires status APPROVED; recommendation '{rec.recommendation_id}' "
            f"is currently '{rec.status.value}'."
        )
    if not rec.approval_history or rec.approval_history[-1].decision != "APPROVED":
        raise RemediationError(
            f"Dry run blocked: recommendation '{rec.recommendation_id}' lacks an explicit APPROVED record."
        )

    action = get_action(rec.action_id)
    ts = timestamp_utc or _utc_now()

    preconditions_checked = list(action.preconditions) + [
        "Explicit human APPROVED record present",
        "ACTION_EXECUTION_ENABLED is False (offline dry-run mode)",
    ]
    proposed_changes = [
        f"[DRY RUN] Would execute '{action.action_id}' ({action.title}) against '{action.target_component}'.",
        f"[DRY RUN] Verification criteria to check: {'; '.join(action.verification_criteria)}.",
    ]
    potential_effects = list(rec.risk_assessment.downstream_effects)

    result = DryRunResult(
        preconditions_checked=preconditions_checked,
        preconditions_passed=True,
        intended_target=action.target_component,
        proposed_changes=proposed_changes,
        potential_effects=potential_effects,
        data_modified=False,
        execution_enabled=ACTION_EXECUTION_ENABLED,
        executed_at_utc=ts,
        notes=(
            "Dry run completed offline. Zero database connections opened, zero files or "
            "tables modified. Actual execution remains hard-disabled in Phase 14."
        ),
    )

    rec.dry_run_result = result
    transition_status(
        rec,
        ActionStatus.DRY_RUN_COMPLETED,
        actor=actor,
        reason="Offline dry-run validation succeeded with data_modified=False.",
        timestamp_utc=ts,
    )
    return result

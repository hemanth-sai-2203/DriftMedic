"""Explicit human-in-the-loop state machine and approval workflow."""

from __future__ import annotations

from datetime import datetime, timezone

from analytics.remediation.models import (
    ActionStatus,
    ApprovalRecord,
    Recommendation,
    RemediationError,
)

ALLOWED_TRANSITIONS: dict[ActionStatus, frozenset[ActionStatus]] = {
    ActionStatus.PROPOSED: frozenset(
        {ActionStatus.PENDING_APPROVAL, ActionStatus.CANCELLED, ActionStatus.EXPIRED}
    ),
    ActionStatus.PENDING_APPROVAL: frozenset(
        {ActionStatus.APPROVED, ActionStatus.REJECTED, ActionStatus.CANCELLED, ActionStatus.EXPIRED}
    ),
    ActionStatus.APPROVED: frozenset(
        {ActionStatus.DRY_RUN_COMPLETED, ActionStatus.CANCELLED, ActionStatus.EXPIRED}
    ),
    ActionStatus.DRY_RUN_COMPLETED: frozenset(
        {ActionStatus.READY_FOR_EXECUTION, ActionStatus.FAILED, ActionStatus.CANCELLED}
    ),
    ActionStatus.READY_FOR_EXECUTION: frozenset(),
    ActionStatus.REJECTED: frozenset(),
    ActionStatus.CANCELLED: frozenset(),
    ActionStatus.FAILED: frozenset(),
    ActionStatus.EXPIRED: frozenset(),
}

TERMINAL_STATUSES: frozenset[ActionStatus] = frozenset(
    {
        ActionStatus.READY_FOR_EXECUTION,
        ActionStatus.REJECTED,
        ActionStatus.CANCELLED,
        ActionStatus.FAILED,
        ActionStatus.EXPIRED,
    }
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def transition_status(
    rec: Recommendation,
    new_status: ActionStatus,
    *,
    actor: str,
    reason: str,
    timestamp_utc: str | None = None,
) -> Recommendation:
    """Validate and apply an explicit state transition with audit history."""
    if not actor or not actor.strip():
        raise RemediationError("State transition requires a non-empty actor identifier.")
    if not reason or not reason.strip():
        raise RemediationError("State transition requires a non-empty reason.")

    allowed = ALLOWED_TRANSITIONS.get(rec.status, frozenset())
    if new_status not in allowed:
        raise RemediationError(
            f"Invalid transition for '{rec.recommendation_id}': "
            f"{rec.status.value} -> {new_status.value}. Allowed: "
            f"{sorted(s.value for s in allowed) or 'none (terminal state)'}."
        )

    ts = timestamp_utc or _utc_now()
    rec.status_history.append(
        {
            "from_status": rec.status.value,
            "to_status": new_status.value,
            "actor": actor.strip(),
            "reason": reason.strip(),
            "timestamp_utc": ts,
        }
    )
    rec.status = new_status
    if new_status in (ActionStatus.REJECTED, ActionStatus.FAILED, ActionStatus.CANCELLED):
        rec.failure_or_rejection_reason = reason.strip()
    return rec


def apply_approval(
    rec: Recommendation,
    *,
    approver_id: str,
    approver_role: str,
    decision: str,
    reason: str,
    timestamp_utc: str | None = None,
) -> Recommendation:
    """Record an explicit human approval or rejection decision.

    No approval is ever inferred from recommendation existence or dry-run success.
    """
    if not approver_id or not approver_id.strip():
        raise RemediationError("Approval requires a non-empty approver_id.")
    if not approver_role or not approver_role.strip():
        raise RemediationError("Approval requires a non-empty approver_role.")
    if not reason or not reason.strip():
        raise RemediationError("Approval requires a non-empty reason.")

    norm_decision = decision.strip().upper()
    if norm_decision not in ("APPROVED", "REJECTED"):
        raise RemediationError(f"Unsupported approval decision '{decision}'. Use APPROVED or REJECTED.")

    if rec.status != ActionStatus.PENDING_APPROVAL:
        raise RemediationError(
            f"Cannot record approval decision when recommendation '{rec.recommendation_id}' "
            f"is in state '{rec.status.value}'. Submit to PENDING_APPROVAL first."
        )

    role = approver_role.strip()
    required_roles = rec.risk_assessment.required_authorization
    if role not in required_roles:
        raise RemediationError(
            f"Approver role '{role}' is not authorized for '{rec.recommendation_id}' "
            f"(risk={rec.risk_assessment.risk_level.value}). Required one of: {required_roles}."
        )

    ts = timestamp_utc or _utc_now()
    rec.approval_history.append(
        ApprovalRecord(
            approver_id=approver_id.strip(),
            approver_role=role,
            decision=norm_decision,
            reason=reason.strip(),
            timestamp_utc=ts,
        )
    )
    target_status = ActionStatus.APPROVED if norm_decision == "APPROVED" else ActionStatus.REJECTED
    return transition_status(
        rec,
        target_status,
        actor=f"{approver_id.strip()} ({role})",
        reason=reason.strip(),
        timestamp_utc=ts,
    )

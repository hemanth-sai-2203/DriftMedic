"""Local policy, role-based authorization, and separation-of-duties checks.

IMPORTANT: Local CLI identities are self-reported strings for offline workflow
testing and do NOT provide real authentication. External authentication is
deferred to future backend phases.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from analytics.remediation.models import ACTION_EXECUTION_ENABLED, ActionStatus, Recommendation
from analytics.sandbox.models import (
    SANDBOX_LIVE_EXECUTION_ENABLED,
    SandboxError,
    SandboxPolicyConfig,
)


def _parse_iso_utc(value: str) -> datetime:
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def extract_submitter_id(rec: Recommendation) -> str:
    """Resolve the actor who submitted the recommendation to PENDING_APPROVAL."""
    for entry in rec.status_history:
        if entry.get("to_status") == ActionStatus.PENDING_APPROVAL.value:
            actor = str(entry.get("actor", "")).strip()
            if actor:
                return actor
    raise SandboxError(
        f"Recommendation '{rec.recommendation_id}' lacks a PENDING_APPROVAL submitter "
        "in status_history."
    )


class SandboxPolicyEnforcer:
    """Enforces fail-closed offline sandbox eligibility, roles, TTL, and SoD."""

    def __init__(self, config: SandboxPolicyConfig | None = None) -> None:
        self.config = config or SandboxPolicyConfig()

    def assert_execution_flags_safe(self) -> None:
        if ACTION_EXECUTION_ENABLED is not False:
            raise SandboxError("Safety violation: ACTION_EXECUTION_ENABLED must remain False.")
        if SANDBOX_LIVE_EXECUTION_ENABLED is not False:
            raise SandboxError("Safety violation: SANDBOX_LIVE_EXECUTION_ENABLED must remain False.")
        if self.config.allow_data_mutation is not False:
            raise SandboxError("Safety violation: allow_data_mutation must be False in Phase 15.")

    def check_readiness(
        self,
        *,
        rec: Recommendation,
        executor_id: str,
        plan_completed_at_utc: str,
        now_utc: datetime | None = None,
    ) -> dict[str, str]:
        """Validate all preconditions before allowing offline sandbox verification."""
        self.assert_execution_flags_safe()

        norm_executor = (executor_id or "").strip()
        if not norm_executor:
            raise SandboxError("executor_id must be a non-empty string.")

        # 1. Recommendation must be READY_FOR_EXECUTION with completed dry run
        if rec.status != ActionStatus.READY_FOR_EXECUTION:
            raise SandboxError(
                f"Recommendation '{rec.recommendation_id}' must be in status "
                f"READY_FOR_EXECUTION (found '{rec.status.value}')."
            )
        if rec.dry_run_result is None or not rec.dry_run_result.preconditions_passed:
            raise SandboxError(
                f"Recommendation '{rec.recommendation_id}' lacks a passing Phase 14 dry-run result."
            )
        if rec.dry_run_result.data_modified is not False:
            raise SandboxError("Phase 14 dry-run unexpectedly reported data_modified=True.")

        # 2. Only approved read-only audit actions are allowed in Phase 15
        if rec.action_id not in self.config.allowed_audit_actions:
            raise SandboxError(
                f"Action '{rec.action_id}' is not permitted in Phase 15 offline sandbox."
            )

        # 3. Explicit APPROVED record and role authorization check
        if not rec.approval_history or rec.approval_history[-1].decision != "APPROVED":
            raise SandboxError(
                f"Recommendation '{rec.recommendation_id}' lacks an explicit APPROVED record."
            )
        latest_approval = rec.approval_history[-1]
        approver_id = latest_approval.approver_id.strip()
        approver_role = latest_approval.approver_role.strip()
        required_roles = rec.risk_assessment.required_authorization
        if approver_role not in required_roles:
            raise SandboxError(
                f"Approver role '{approver_role}' is unauthorized for '{rec.recommendation_id}' "
                f"(risk={rec.risk_assessment.risk_level.value}). Required: {required_roles}."
            )

        # 4. Separation of duties: distinct submitter, approver, and executor IDs
        submitter_id = extract_submitter_id(rec)
        if self.config.require_distinct_identities:
            identities = {
                "submitter_id": submitter_id,
                "approver_id": approver_id,
                "executor_id": norm_executor,
            }
            if len(set(identities.values())) != 3:
                raise SandboxError(
                    "Separation-of-duties violation: submitter_id, approver_id, and executor_id "
                    f"must all be distinct (got {identities})."
                )

        # 5. Plan TTL expiry check
        now = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
        plan_time = _parse_iso_utc(plan_completed_at_utc)
        max_age = timedelta(hours=self.config.max_plan_age_hours)
        if now - plan_time > max_age:
            raise SandboxError(
                f"Remediation plan expired for sandbox execution: completed at "
                f"{plan_completed_at_utc}, max age {self.config.max_plan_age_hours}h."
            )

        return {
            "submitter_id": submitter_id,
            "approver_id": approver_id,
            "approver_role": approver_role,
            "executor_id": norm_executor,
        }

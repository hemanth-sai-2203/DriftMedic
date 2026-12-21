"""Before/after verification pipeline on an isolated disposable Neon child branch.

Reuses `analytics.execution.neon_client.NeonBranchClient` for fail-closed branch
creation, targeting validation, and identity-safe cleanup.
"""

from __future__ import annotations

from typing import Any, Callable

from analytics.branch_remediation import BRANCH_VERIFICATION_LIVE_ENABLED
from analytics.branch_remediation.models import (
    DQComparison,
    ProposalStatus,
    RemediationProposal,
    VerificationRun,
    VerificationVerdict,
)
from analytics.execution.neon_client import NeonBranchClient, NeonBranchError


def compare_dq_states(
    before_state: dict[str, Any],
    after_state: dict[str, Any],
    *,
    masking_warnings: list[str] | None = None,
) -> tuple[DQComparison, VerificationVerdict]:
    """Compare before/after DQ states without rewarding masked source faults."""
    before_failed = set(before_state.get("failed_rules", []))
    after_failed = set(after_state.get("failed_rules", []))

    resolved = sorted(before_failed - after_failed)
    new_reg = sorted(after_failed - before_failed)
    unchanged = sorted(before_failed & after_failed)
    source_masked = bool(masking_warnings)

    comp = DQComparison(
        before_failures=len(before_failed),
        after_failures=len(after_failed),
        new_regressions=len(new_reg),
        resolved_target_failures=len(resolved),
        unchanged_failures=len(unchanged),
        source_fault_masked=source_masked,
        warnings=list(masking_warnings or []),
    )

    if after_state.get("dbt_status") == "ERROR" or after_state.get("dq_status") == "ERROR":
        return comp, VerificationVerdict.FAILED
    if source_masked:
        return comp, VerificationVerdict.REJECTED
    if new_reg:
        return comp, VerificationVerdict.REJECTED
    if not resolved and unchanged:
        return comp, VerificationVerdict.INCONCLUSIVE
    if resolved and not new_reg and not unchanged:
        return comp, VerificationVerdict.VERIFIED
    if resolved and unchanged:
        return comp, VerificationVerdict.VERIFIED_WITH_WARNINGS
    return comp, VerificationVerdict.INCONCLUSIVE


def run_branch_verification(
    *,
    run_id: str,
    proposal: RemediationProposal,
    neon_client: NeonBranchClient,
    execute_workload: Callable[[str], tuple[dict[str, Any], dict[str, Any]]],
    masking_warnings: list[str] | None = None,
    live_enabled: bool = BRANCH_VERIFICATION_LIVE_ENABLED,
) -> VerificationRun:
    """Run controlled before/after verification on a disposable child branch.

    In offline mode (`live_enabled=False`), callers pass a mock-transport
    `NeonBranchClient` and simulated `execute_workload(branch_id)`.
    """
    if proposal.status != ProposalStatus.VALIDATED:
        return VerificationRun(
            run_id=run_id,
            proposal_id=proposal.proposal_id,
            disposable_branch_id=None,
            parent_branch_id=neon_client.approved_parent_branch_id,
            base_commit=proposal.base_commit,
            patch_hash=proposal.patch_hash,
            before_state={},
            after_state={},
            dq_comparison=None,
            verdict=VerificationVerdict.REJECTED,
            diagnostics=[f"Proposal status must be VALIDATED before verification; got {proposal.status.value}."],
            branch_cleaned_up=False,
            live_mode=live_enabled,
        )

    branch = None
    cleaned = False
    diagnostics: list[str] = []
    before_state: dict[str, Any] = {}
    after_state: dict[str, Any] = {}
    comparison: DQComparison | None = None
    verdict = VerificationVerdict.FAILED

    try:
        branch = neon_client.create_disposable_branch(run_id=run_id)
        neon_client.validate_execution_target(branch)
        before_state, after_state = execute_workload(branch.branch_id)
        comparison, verdict = compare_dq_states(
            before_state,
            after_state,
            masking_warnings=masking_warnings,
        )
        diagnostics.append(f"Verification verdict: {verdict.value}.")
    except NeonBranchError as exc:
        diagnostics.append(f"Neon branch policy error: {exc}")
        verdict = VerificationVerdict.FAILED
    except Exception as exc:
        diagnostics.append(f"Verification execution error: {exc}")
        verdict = VerificationVerdict.FAILED
    finally:
        if branch is not None:
            try:
                cleaned = neon_client.delete_disposable_branch(branch, expected_run_id=run_id)
            except NeonBranchError as exc:
                diagnostics.append(f"Branch cleanup failed: {exc}")
                cleaned = False

    return VerificationRun(
        run_id=run_id,
        proposal_id=proposal.proposal_id,
        disposable_branch_id=branch.branch_id if branch else None,
        parent_branch_id=neon_client.approved_parent_branch_id,
        base_commit=proposal.base_commit,
        patch_hash=proposal.patch_hash,
        before_state=before_state,
        after_state=after_state,
        dq_comparison=comparison,
        verdict=verdict,
        diagnostics=diagnostics,
        branch_cleaned_up=cleaned,
        live_mode=live_enabled,
    )

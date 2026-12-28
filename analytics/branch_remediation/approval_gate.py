"""Explicit human approval gate with patch-hash binding and separation of duties."""

from __future__ import annotations

from analytics.branch_remediation.models import (
    ApprovalRecord,
    ProposalStatus,
    RemediationProposal,
    VerificationRun,
    VerificationVerdict,
)


class ApprovalError(RuntimeError):
    """Raised when approval policy, SoD, or patch-hash binding fails."""


_APPROVABLE_STATUSES = frozenset(
    {
        ProposalStatus.VALIDATED,
        ProposalStatus.VERIFIED,
        ProposalStatus.AWAITING_APPROVAL,
    }
)


def approve_proposal(
    *,
    proposal: RemediationProposal,
    verification: VerificationRun,
    approver_id: str,
    decision: str,
    rejection_reason: str | None = None,
) -> ApprovalRecord:
    """Record explicit human approval or rejection bound to the exact verified patch hash."""
    if not approver_id or not approver_id.strip():
        raise ApprovalError("approver_id is required.")
    if approver_id == proposal.proposer_id:
        raise ApprovalError(
            f"Separation-of-duties violation: proposer '{proposal.proposer_id}' cannot approve their own proposal."
        )
    if decision not in ("APPROVED", "REJECTED"):
        raise ApprovalError(f"Invalid approval decision '{decision}'.")

    if decision == "APPROVED":
        if proposal.status not in _APPROVABLE_STATUSES:
            raise ApprovalError(
                f"Cannot approve proposal in status '{proposal.status.value}'; "
                f"expected one of {sorted(s.value for s in _APPROVABLE_STATUSES)}."
            )
        if verification.proposal_id != proposal.proposal_id:
            raise ApprovalError("Verification run does not belong to this proposal.")
        if verification.patch_hash != proposal.patch_hash:
            raise ApprovalError(
                "Patch hash mismatch: proposal was modified after verification. Reverification required."
            )
        if verification.verdict not in (
            VerificationVerdict.VERIFIED,
            VerificationVerdict.VERIFIED_WITH_WARNINGS,
        ):
            raise ApprovalError(
                f"Cannot approve proposal with verification verdict '{verification.verdict.value}'."
            )
        proposal.status = ProposalStatus.APPROVED
    else:
        if proposal.status == ProposalStatus.PR_CREATED:
            raise ApprovalError("Cannot reject a proposal after PR creation.")
        proposal.status = ProposalStatus.REJECTED

    return ApprovalRecord(
        proposal_id=proposal.proposal_id,
        verification_run_id=verification.run_id,
        approver_id=approver_id,
        decision=decision,
        approved_patch_hash=proposal.patch_hash,
        rejection_reason=rejection_reason,
    )


def ensure_pr_handoff_allowed(
    proposal: RemediationProposal,
    approval: ApprovalRecord,
    verification: VerificationRun,
    *,
    require_branch_cleanup: bool = False,
) -> None:
    """Fail closed before any Git/PR handoff if approval, cleanup, or patch binding is stale."""
    if proposal.status != ProposalStatus.APPROVED:
        raise ApprovalError(f"Proposal status must be APPROVED for PR handoff; got {proposal.status.value}.")
    if approval.decision != "APPROVED":
        raise ApprovalError("Rejected proposal cannot proceed to PR creation.")
    if approval.approved_patch_hash != proposal.patch_hash:
        raise ApprovalError("Approved patch hash no longer matches proposal patch hash.")
    if verification.patch_hash != proposal.patch_hash:
        raise ApprovalError("Verification patch hash no longer matches proposal patch hash.")
    if verification.verdict not in (
        VerificationVerdict.VERIFIED,
        VerificationVerdict.VERIFIED_WITH_WARNINGS,
    ):
        raise ApprovalError(
            f"Cannot hand off proposal with verification verdict '{verification.verdict.value}'."
        )
    if require_branch_cleanup and not verification.branch_cleaned_up:
        raise ApprovalError(
            "Temporary Neon verification branch was not cleanly deleted; handoff blocked until cleanup is verified."
        )
    if approval.approver_id == proposal.proposer_id:
        raise ApprovalError("Separation-of-duties violation on PR handoff.")

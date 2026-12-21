"""Controlled GitHub draft PR handoff using explicit file allowlists.

Live PR creation is disabled by default (`GITHUB_PR_LIVE_ENABLED = False`).
Never runs `git add -A`, never force-pushes, and never auto-merges.
"""

from __future__ import annotations

from typing import Any, Protocol

from analytics.branch_remediation import GITHUB_PR_LIVE_ENABLED
from analytics.branch_remediation.approval_gate import ensure_pr_handoff_allowed
from analytics.branch_remediation.models import (
    ApprovalRecord,
    ProposalStatus,
    PullRequestHandoff,
    RemediationProposal,
    VerificationRun,
)


class GitHubHTTPTransport(Protocol):
    """Injected HTTP transport for offline-testable GitHub PR creation."""

    def post_json(self, path: str, body: dict[str, Any]) -> dict[str, Any]: ...


def build_pr_body(
    proposal: RemediationProposal,
    verification: VerificationRun,
    approval: ApprovalRecord,
) -> str:
    comp = verification.dq_comparison
    comp_text = (
        f"Before failures: {comp.before_failures}, After failures: {comp.after_failures}, "
        f"New regressions: {comp.new_regressions}, Resolved: {comp.resolved_target_failures}"
        if comp
        else "No DQ comparison recorded."
    )
    return (
        f"## DriftMedic Verified Remediation Proposal\n\n"
        f"- **Incident ID:** `{proposal.incident_id}`\n"
        f"- **Proposal ID:** `{proposal.proposal_id}`\n"
        f"- **Patch Hash (SHA-256):** `{proposal.patch_hash}`\n"
        f"- **RCA Hypothesis:** `{proposal.rca_hypothesis_id or 'N/A'}`\n"
        f"- **Verification Run:** `{verification.run_id}` (`{verification.verdict.value}`)\n"
        f"- **DQ Comparison:** {comp_text}\n"
        f"- **Risk Level:** `{proposal.risk_level}`\n"
        f"- **Approved By:** `{approval.approver_id}`\n\n"
        f"### Target Files\n"
        + "\n".join(f"- `{p}`" for p in proposal.target_files)
        + "\n\n*Draft PR created by DriftMedic. Human review and merge required.*"
    )


def create_draft_pr_handoff(
    *,
    proposal: RemediationProposal,
    verification: VerificationRun,
    approval: ApprovalRecord,
    source_branch: str,
    transport: GitHubHTTPTransport | None = None,
    live_enabled: bool = GITHUB_PR_LIVE_ENABLED,
) -> PullRequestHandoff:
    """Create a draft GitHub PR handoff after verifying approval and patch-hash binding."""
    ensure_pr_handoff_allowed(proposal, approval, verification)

    handoff = PullRequestHandoff(
        repository=proposal.target_repository,
        source_branch=source_branch,
        target_branch=proposal.base_branch,
        proposal_id=proposal.proposal_id,
        verification_run_id=verification.run_id,
        patch_hash=proposal.patch_hash,
        approval_approver_id=approval.approver_id,
        draft=True,
    )

    if not live_enabled and transport is None:
        handoff.creation_status = "SKIPPED_OFFLINE"
        handoff.error_message = "GITHUB_PR_LIVE_ENABLED is False and no transport provided."
        return handoff

    assert transport is not None
    try:
        resp = transport.post_json(
            f"/repos/{proposal.target_repository}/pulls",
            {
                "title": f"[DriftMedic] {proposal.patch_description[:80]}",
                "head": source_branch,
                "base": proposal.base_branch,
                "body": build_pr_body(proposal, verification, approval),
                "draft": True,
            },
        )
        handoff.pr_number = resp.get("number")
        handoff.pr_url = resp.get("html_url")
        handoff.creation_status = "CREATED"
        proposal.status = ProposalStatus.PR_CREATED
    except Exception as exc:
        handoff.creation_status = "FAILED"
        handoff.error_message = str(exc)

    return handoff

"""Controlled GitHub draft PR handoff using explicit file allowlists.

Live PR creation is disabled by default (`GITHUB_PR_LIVE_ENABLED = False`).
Never runs `git add -A`, never force-pushes, and never auto-merges.
"""

from __future__ import annotations

import base64
from typing import Any, Protocol

import httpx

from analytics.branch_remediation import GITHUB_PR_LIVE_ENABLED
from analytics.branch_remediation.approval_gate import ApprovalError, ensure_pr_handoff_allowed
from analytics.branch_remediation.models import (
    ApprovalRecord,
    PatchFileChange,
    ProposalStatus,
    PullRequestHandoff,
    RemediationProposal,
    VerificationRun,
)
from analytics.observability.logging import redact_string

_PROTECTED_TARGET_BRANCHES = frozenset({"main", "master"})
GITHUB_API_BASE_URL = "https://api.github.com"


def _validate_source_branch(source_branch: str, target_branch: str) -> None:
    sb = (source_branch or "").strip()
    if not sb or any(ch in sb for ch in (" ", "..", "\\", "~", "^", ":", "?", "*", "[")):
        raise ApprovalError(f"Unsafe remediation source_branch '{source_branch}'.")
    if sb == target_branch or sb in _PROTECTED_TARGET_BRANCHES:
        raise ApprovalError(
            f"Remediation source_branch '{sb}' must be a dedicated branch, not '{target_branch}' or a protected branch."
        )


class GitHubHTTPTransport(Protocol):
    """Injected HTTP transport for offline-testable GitHub PR creation."""

    def post_json(self, path: str, body: dict[str, Any]) -> dict[str, Any]: ...


class GitHubHttpxTransport:
    """Real GitHub REST API v3 transport using a least-privilege Bearer token.

    Never force-pushes, never writes to protected base branches, and never auto-merges.
    """

    def __init__(
        self,
        *,
        token: str,
        base_url: str = GITHUB_API_BASE_URL,
        timeout_seconds: float = 20.0,
        client: httpx.Client | None = None,
    ) -> None:
        if not token or not token.strip():
            raise ApprovalError("GitHub token must be non-empty.")
        if not base_url.startswith("https://"):
            raise ApprovalError("GitHub API base URL must use https://.")
        self._token = token.strip()
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout_seconds
        self._client = client

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }

    def _request(self, method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        if not path.startswith("/"):
            raise ApprovalError(f"GitHub API path must start with '/': '{path}'.")
        url = f"{self._base_url}{path}"
        try:
            if self._client is not None:
                resp = self._client.request(
                    method, url, json=body, headers=self._headers(), timeout=self._timeout
                )
            else:
                with httpx.Client(timeout=self._timeout) as client:
                    resp = client.request(method, url, json=body, headers=self._headers())
        except Exception as exc:
            raise RuntimeError(
                f"GitHub API transport error on {method} {path}: {redact_string(str(exc))}"
            ) from None
        if resp.status_code >= 400:
            raise RuntimeError(
                f"GitHub API error HTTP {resp.status_code} on {method} {path}: "
                f"{redact_string(resp.text[:300])}"
            )
        if not resp.content:
            return {}
        data = resp.json()
        return data if isinstance(data, dict) else {"data": data}

    def get_json(self, path: str) -> dict[str, Any]:
        return self._request("GET", path)

    def post_json(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", path, body=body)

    def put_json(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        return self._request("PUT", path, body=body)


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
    file_changes: list[PatchFileChange] | None = None,
    require_branch_cleanup: bool = False,
) -> PullRequestHandoff:
    """Create a draft GitHub PR handoff after verifying approval and patch-hash binding.

    When `file_changes` is supplied and the transport supports `get_json` + `put_json`,
    this also verifies the approved base commit ref, creates the dedicated branch ref
    (never force-pushing or touching protected branches), and commits only allowlisted files.
    """
    ensure_pr_handoff_allowed(
        proposal,
        approval,
        verification,
        require_branch_cleanup=require_branch_cleanup,
    )
    _validate_source_branch(source_branch, proposal.base_branch)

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

    if transport is None:
        handoff.creation_status = "SKIPPED_OFFLINE" if not live_enabled else "FAILED"
        handoff.error_message = (
            "GITHUB_PR_LIVE_ENABLED is False and no transport provided."
            if not live_enabled
            else "Live GitHub HTTP transport is not configured."
        )
        return handoff

    try:
        if (
            file_changes
            and hasattr(transport, "get_json")
            and hasattr(transport, "put_json")
        ):
            repo = proposal.target_repository
            # 1. Confirm base branch still points at the exact approved base commit.
            base_ref = transport.get_json(f"/repos/{repo}/git/ref/heads/{proposal.base_branch}")  # type: ignore[attr-defined]
            head_sha = str((base_ref.get("object") or {}).get("sha", ""))
            if head_sha and head_sha != proposal.base_commit:
                raise RuntimeError(
                    f"Base branch '{proposal.base_branch}' moved from approved commit "
                    f"'{proposal.base_commit}' to '{head_sha}'."
                )
            # 2. Create dedicated branch at the approved base commit (no force push).
            transport.post_json(
                f"/repos/{repo}/git/refs",
                {
                    "ref": f"refs/heads/{source_branch}",
                    "sha": proposal.base_commit,
                },
            )
            # 3. Commit ONLY the allowlisted changed file(s).
            for ch in file_changes:
                if ch.relative_path not in proposal.target_files:
                    raise RuntimeError(
                        f"File '{ch.relative_path}' is not in approved proposal target_files."
                    )
                existing = transport.get_json(  # type: ignore[attr-defined]
                    f"/repos/{repo}/contents/{ch.relative_path}?ref={proposal.base_commit}"
                )
                file_sha = existing.get("sha")
                put_body: dict[str, Any] = {
                    "message": f"fix(driftmedic): {proposal.patch_description[:72]}",
                    "content": base64.b64encode(ch.proposed_content.encode("utf-8")).decode("ascii"),
                    "branch": source_branch,
                }
                if file_sha:
                    put_body["sha"] = file_sha
                transport.put_json(f"/repos/{repo}/contents/{ch.relative_path}", put_body)  # type: ignore[attr-defined]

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
        handoff.error_message = redact_string(str(exc))

    return handoff

"""Structured domain models for Official Phase 17 branch-verified remediation."""

from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class ProposalStatus(str, Enum):
    PROPOSED = "PROPOSED"
    VALIDATED = "VALIDATED"
    VALIDATION_FAILED = "VALIDATION_FAILED"
    BRANCH_VERIFICATION_RUNNING = "BRANCH_VERIFICATION_RUNNING"
    VERIFIED = "VERIFIED"
    VERIFICATION_FAILED = "VERIFICATION_FAILED"
    AWAITING_APPROVAL = "AWAITING_APPROVAL"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    PR_CREATED = "PR_CREATED"
    HANDOFF_FAILED = "HANDOFF_FAILED"
    CLEANUP_FAILED = "CLEANUP_FAILED"


class VerificationVerdict(str, Enum):
    VERIFIED = "VERIFIED"
    VERIFIED_WITH_WARNINGS = "VERIFIED_WITH_WARNINGS"
    REJECTED = "REJECTED"
    FAILED = "FAILED"
    INCONCLUSIVE = "INCONCLUSIVE"


@dataclass(frozen=True)
class PatchFileChange:
    relative_path: str
    original_content: str
    proposed_content: str

    def file_hash(self) -> str:
        return sha256_text(self.proposed_content)


@dataclass
class PatchValidationResult:
    valid: bool
    patch_hash: str
    unified_diff: str
    changed_file_hashes: dict[str, str]
    destructive_findings: list[str] = field(default_factory=list)
    masking_warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    risk_level: str = "LOW"  # LOW | MEDIUM | HIGH

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class RemediationProposal:
    proposal_id: str
    incident_id: str
    candidate_patch_id: str
    target_repository: str
    base_commit: str
    base_branch: str
    target_files: list[str]
    patch_description: str
    unified_diff: str
    patch_hash: str
    changed_file_hashes: dict[str, str]
    rca_hypothesis_id: str | None
    evidence_ids: list[str]
    affected_models: list[str] = field(default_factory=list)
    affected_columns: list[str] = field(default_factory=list)
    risk_level: str = "MEDIUM"
    proposer_id: str = "system"
    status: ProposalStatus = ProposalStatus.PROPOSED
    validation_errors: list[str] = field(default_factory=list)
    created_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["status"] = self.status.value
        return d


@dataclass
class DQComparison:
    before_failures: int
    after_failures: int
    new_regressions: int
    resolved_target_failures: int
    unchanged_failures: int
    source_fault_masked: bool = False
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class VerificationRun:
    run_id: str
    proposal_id: str
    disposable_branch_id: str | None
    parent_branch_id: str
    base_commit: str
    patch_hash: str
    before_state: dict[str, Any]
    after_state: dict[str, Any]
    dq_comparison: DQComparison | None
    verdict: VerificationVerdict
    diagnostics: list[str] = field(default_factory=list)
    branch_cleaned_up: bool = False
    live_mode: bool = False
    created_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return {
            **asdict(self),
            "verdict": self.verdict.value,
            "dq_comparison": self.dq_comparison.to_dict() if self.dq_comparison else None,
        }


@dataclass
class ApprovalRecord:
    proposal_id: str
    verification_run_id: str
    approver_id: str
    decision: str  # "APPROVED" | "REJECTED"
    approved_patch_hash: str
    approval_scope: str = "branch_verified_pr_handoff"
    rejection_reason: str | None = None
    timestamp: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class PullRequestHandoff:
    repository: str
    source_branch: str
    target_branch: str
    proposal_id: str
    verification_run_id: str
    patch_hash: str
    approval_approver_id: str
    pr_number: int | None = None
    pr_url: str | None = None
    draft: bool = True
    creation_status: str = "PENDING"  # "CREATED" | "SKIPPED_OFFLINE" | "FAILED"
    error_message: str | None = None
    created_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

"""Strict Pydantic schemas for private authenticated Phase 17 remediation APIs.

Security invariant: caller-supplied `proposer_id`, `approver_id`, `original_content`,
`roles`, or arbitrary `target_repository` fields are NEVER accepted (`extra="forbid"`).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ProposalCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    incident_id: str = Field(..., min_length=1, max_length=36)
    target_file_path: str = Field(..., min_length=1, max_length=255)
    base_commit: str = Field(..., min_length=7, max_length=64, pattern=r"^[a-fA-F0-9]+$")
    proposed_content: str = Field(..., min_length=1, max_length=65536)
    patch_description: str = Field(..., min_length=1, max_length=500)
    rca_hypothesis_id: str | None = Field(default=None, max_length=128)
    evidence_ids: list[str] = Field(default_factory=list, max_length=100)
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=128)


class ProposalUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    proposed_content: str = Field(..., min_length=1, max_length=65536)
    patch_description: str | None = Field(default=None, min_length=1, max_length=500)


class VerifyProposalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    idempotency_key: str | None = Field(default=None, min_length=1, max_length=128)


class ApproveProposalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    verification_run_id: str = Field(..., min_length=1, max_length=64)
    expected_patch_hash: str = Field(..., min_length=64, max_length=64)
    reason: str | None = Field(default=None, max_length=1000)


class RejectProposalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    verification_run_id: str | None = Field(default=None, max_length=64)
    reason: str = Field(..., min_length=1, max_length=1000)


class HandoffRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_branch: str | None = Field(default=None, max_length=255)
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=128)


class ProposalResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    incident_id: str
    idempotency_key: str | None
    proposer_identity: str
    target_repository: str
    base_branch: str
    base_commit: str
    target_file_path: str
    patch_description: str
    original_content_hash: str
    proposed_content_hash: str
    patch_hash: str
    unified_diff: str
    status: str
    risk_level: str
    rca_hypothesis_id: str | None
    evidence_ids_json: list[str]
    warnings_json: list[str]
    errors_json: list[str]
    destructive_findings_json: list[str]
    created_at: datetime
    updated_at: datetime


class ProposalListResponse(BaseModel):
    items: list[ProposalResponse]
    total: int
    offset: int
    limit: int


class VerificationRunResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    proposal_id: str
    idempotency_key: str | None
    requested_by_identity: str
    parent_branch_id: str
    child_branch_id: str | None
    base_commit: str
    patch_hash: str
    status: str
    verdict: str
    before_metrics_json: dict[str, Any]
    after_metrics_json: dict[str, Any]
    dq_comparison_json: dict[str, Any] | None
    sql_dbt_results_json: dict[str, Any]
    evidence_json: dict[str, Any]
    diagnostics_json: list[str]
    branch_cleaned_up: bool
    cleanup_status: str
    cleanup_error: str | None
    live_mode: bool
    started_at: datetime
    completed_at: datetime | None


class ApprovalResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    proposal_id: str
    verification_run_id: str
    patch_hash: str
    approver_identity: str
    decision: str
    reason: str | None
    recorded_at: datetime


class GitHubHandoffResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    proposal_id: str
    verification_run_id: str
    idempotency_key: str | None
    approved_patch_hash: str
    repository: str
    source_branch: str
    target_branch: str
    pr_number: int | None
    pr_url: str | None
    draft: bool
    status: str
    error_message: str | None
    requested_by_identity: str
    created_at: datetime


class AuditEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    seq: int
    proposal_id: str
    actor_identity: str
    action: str
    previous_state: str | None
    new_state: str | None
    patch_hash: str | None
    verification_run_id: str | None
    correlation_id: str | None
    prev_event_sha256: str
    event_sha256: str
    details_json: dict[str, Any]
    recorded_at: datetime

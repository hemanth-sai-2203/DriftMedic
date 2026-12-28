"""SQLAlchemy 2.x ORM models for Official Phase 17 branch-verified remediation.

PostgreSQL-compatible (also runs on disposable SQLite for offline migration tests).
Note: `remediation_audit_events` implements an application-level SHA-256
hash-chained, append-only tamper-evident audit history. It is NOT immutable
WORM storage (true immutability requires infrastructure-level append-only sinks).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.app.core.database import Base


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _new_uuid() -> str:
    return str(uuid.uuid4())


class RemediationProposalRecord(Base):
    __tablename__ = "remediation_proposals"
    __table_args__ = (
        Index("ix_remediation_proposals_incident_status", "incident_id", "status"),
        Index("ix_remediation_proposals_proposer", "proposer_identity"),
        Index("ix_remediation_proposals_patch_hash", "patch_hash"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    incident_id: Mapped[str] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False
    )
    idempotency_key: Mapped[str | None] = mapped_column(String(128), unique=True, nullable=True)
    proposer_identity: Mapped[str] = mapped_column(String(255), nullable=False)
    target_repository: Mapped[str] = mapped_column(String(255), nullable=False)
    base_branch: Mapped[str] = mapped_column(String(128), nullable=False, default="main")
    base_commit: Mapped[str] = mapped_column(String(64), nullable=False)
    target_file_path: Mapped[str] = mapped_column(String(255), nullable=False)
    patch_description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    original_content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    proposed_content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    proposed_content: Mapped[str] = mapped_column(Text, nullable=False)
    patch_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    unified_diff: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(40), nullable=False, default="PROPOSED")
    risk_level: Mapped[str] = mapped_column(String(16), nullable=False, default="MEDIUM")
    rca_hypothesis_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    evidence_ids_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    warnings_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    errors_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    destructive_findings_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now
    )

    verification_runs: Mapped[list[VerificationRunRecord]] = relationship(
        back_populates="proposal",
        cascade="all, delete-orphan",
        order_by="VerificationRunRecord.started_at",
    )
    approvals: Mapped[list[ApprovalRecordORM]] = relationship(
        back_populates="proposal",
        cascade="all, delete-orphan",
        order_by="ApprovalRecordORM.recorded_at",
    )
    handoff: Mapped[GitHubHandoffRecord | None] = relationship(
        back_populates="proposal",
        cascade="all, delete-orphan",
        uselist=False,
    )
    audit_events: Mapped[list[RemediationAuditEvent]] = relationship(
        back_populates="proposal",
        cascade="all, delete-orphan",
        order_by="RemediationAuditEvent.seq",
    )


class VerificationRunRecord(Base):
    __tablename__ = "verification_runs"
    __table_args__ = (
        UniqueConstraint(
            "proposal_id", "idempotency_key", name="uq_verification_proposal_idempotency"
        ),
        Index("ix_verification_runs_proposal_id", "proposal_id"),
        Index("ix_verification_runs_patch_hash", "patch_hash"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    proposal_id: Mapped[str] = mapped_column(
        ForeignKey("remediation_proposals.id", ondelete="CASCADE"), nullable=False
    )
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    requested_by_identity: Mapped[str] = mapped_column(String(255), nullable=False)
    parent_branch_id: Mapped[str] = mapped_column(String(128), nullable=False)
    child_branch_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    base_commit: Mapped[str] = mapped_column(String(64), nullable=False)
    patch_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="RUNNING")
    verdict: Mapped[str] = mapped_column(String(32), nullable=False, default="FAILED")
    before_metrics_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    after_metrics_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    dq_comparison_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    sql_dbt_results_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    evidence_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    diagnostics_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    branch_cleaned_up: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    cleanup_status: Mapped[str] = mapped_column(String(32), nullable=False, default="NOT_CREATED")
    cleanup_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    live_mode: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    proposal: Mapped[RemediationProposalRecord] = relationship(back_populates="verification_runs")


class ApprovalRecordORM(Base):
    __tablename__ = "approval_records"
    __table_args__ = (
        UniqueConstraint(
            "proposal_id",
            "verification_run_id",
            "approver_identity",
            "decision",
            name="uq_approval_proposal_run_actor_decision",
        ),
        Index("ix_approval_records_proposal_id", "proposal_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    proposal_id: Mapped[str] = mapped_column(
        ForeignKey("remediation_proposals.id", ondelete="CASCADE"), nullable=False
    )
    verification_run_id: Mapped[str] = mapped_column(
        ForeignKey("verification_runs.id", ondelete="RESTRICT"), nullable=False
    )
    patch_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    approver_identity: Mapped[str] = mapped_column(String(255), nullable=False)
    decision: Mapped[str] = mapped_column(String(16), nullable=False)  # APPROVED | REJECTED
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )

    proposal: Mapped[RemediationProposalRecord] = relationship(back_populates="approvals")


class GitHubHandoffRecord(Base):
    __tablename__ = "github_handoffs"
    __table_args__ = (
        UniqueConstraint("proposal_id", name="uq_github_handoff_proposal"),
        UniqueConstraint("idempotency_key", name="uq_github_handoff_idempotency"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    proposal_id: Mapped[str] = mapped_column(
        ForeignKey("remediation_proposals.id", ondelete="CASCADE"), nullable=False
    )
    verification_run_id: Mapped[str] = mapped_column(
        ForeignKey("verification_runs.id", ondelete="RESTRICT"), nullable=False
    )
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    approved_patch_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    repository: Mapped[str] = mapped_column(String(255), nullable=False)
    source_branch: Mapped[str] = mapped_column(String(255), nullable=False)
    target_branch: Mapped[str] = mapped_column(String(128), nullable=False)
    pr_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    pr_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    draft: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="PENDING")
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    requested_by_identity: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )

    proposal: Mapped[RemediationProposalRecord] = relationship(back_populates="handoff")


class RemediationAuditEvent(Base):
    """Append-only, SHA-256 hash-chained tamper-evident lifecycle event log."""

    __tablename__ = "remediation_audit_events"
    __table_args__ = (
        UniqueConstraint("proposal_id", "seq", name="uq_remediation_audit_proposal_seq"),
        Index("ix_remediation_audit_proposal_id", "proposal_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    proposal_id: Mapped[str] = mapped_column(
        ForeignKey("remediation_proposals.id", ondelete="CASCADE"), nullable=False
    )
    actor_identity: Mapped[str] = mapped_column(String(255), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    previous_state: Mapped[str | None] = mapped_column(String(40), nullable=True)
    new_state: Mapped[str | None] = mapped_column(String(40), nullable=True)
    patch_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    verification_run_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    correlation_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    prev_event_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    event_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    details_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )

    proposal: Mapped[RemediationProposalRecord] = relationship(back_populates="audit_events")

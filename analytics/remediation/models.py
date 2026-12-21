"""Typed data models, statuses, and exceptions for Phase 14 Controlled Remediation."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any

REMEDIATION_ENGINE_VERSION = "1.0.0"
ACTION_EXECUTION_ENABLED = False  # Hard-disabled in Phase 14 (dry-run only)


class ActionStatus(str, Enum):
    PROPOSED = "PROPOSED"
    PENDING_APPROVAL = "PENDING_APPROVAL"
    APPROVED = "APPROVED"
    DRY_RUN_COMPLETED = "DRY_RUN_COMPLETED"
    READY_FOR_EXECUTION = "READY_FOR_EXECUTION"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"
    FAILED = "FAILED"
    EXPIRED = "EXPIRED"


class RiskLevel(str, Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


class Reversibility(str, Enum):
    REVERSIBLE = "REVERSIBLE"
    PARTIALLY_REVERSIBLE = "PARTIALLY_REVERSIBLE"
    NON_MUTATING = "NON_MUTATING"


class RemediationError(RuntimeError):
    """Raised on invalid transitions, unauthorized approvals, or missing inputs."""


@dataclass(frozen=True)
class RemediationAction:
    action_id: str
    applicable_monitors: tuple[str, ...]
    title: str
    description: str
    expected_outcome: str
    preconditions: tuple[str, ...]
    risk_level: RiskLevel
    required_approver_roles: tuple[str, ...]
    reversibility: Reversibility
    verification_criteria: tuple[str, ...]
    limitations: str
    target_component: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "action_id": self.action_id,
            "applicable_monitors": list(self.applicable_monitors),
            "title": self.title,
            "description": self.description,
            "expected_outcome": self.expected_outcome,
            "preconditions": list(self.preconditions),
            "risk_level": self.risk_level.value,
            "required_approver_roles": list(self.required_approver_roles),
            "reversibility": self.reversibility.value,
            "verification_criteria": list(self.verification_criteria),
            "limitations": self.limitations,
            "target_component": self.target_component,
        }


@dataclass(frozen=True)
class RiskAssessment:
    risk_level: RiskLevel
    downstream_effects: list[str]
    data_integrity_implications: str
    required_authorization: list[str]
    rollback_possible: bool
    manual_investigation_preferred: bool
    auto_approval_allowed: bool

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["risk_level"] = self.risk_level.value
        return d


@dataclass(frozen=True)
class ApprovalRecord:
    approver_id: str
    approver_role: str
    decision: str  # "APPROVED" | "REJECTED"
    reason: str
    timestamp_utc: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class DryRunResult:
    preconditions_checked: list[str]
    preconditions_passed: bool
    intended_target: str
    proposed_changes: list[str]
    potential_effects: list[str]
    data_modified: bool
    execution_enabled: bool
    executed_at_utc: str
    notes: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Recommendation:
    recommendation_id: str
    source_anomaly_id: str | None
    source_explanation_id: str
    monitor_id: str
    metric_name: str
    action_id: str
    action_title: str
    status: ActionStatus
    risk_assessment: RiskAssessment
    rationale: str
    evidence_summary: list[str]
    limitations: str
    approval_history: list[ApprovalRecord] = field(default_factory=list)
    dry_run_result: DryRunResult | None = None
    failure_or_rejection_reason: str | None = None
    status_history: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "recommendation_id": self.recommendation_id,
            "source_anomaly_id": self.source_anomaly_id,
            "source_explanation_id": self.source_explanation_id,
            "monitor_id": self.monitor_id,
            "metric_name": self.metric_name,
            "action_id": self.action_id,
            "action_title": self.action_title,
            "status": self.status.value,
            "risk_assessment": self.risk_assessment.to_dict(),
            "rationale": self.rationale,
            "evidence_summary": self.evidence_summary,
            "limitations": self.limitations,
            "approval_history": [a.to_dict() for a in self.approval_history],
            "dry_run_result": self.dry_run_result.to_dict() if self.dry_run_result else None,
            "failure_or_rejection_reason": self.failure_or_rejection_reason,
            "status_history": self.status_history,
        }


@dataclass(frozen=True)
class RemediationPlanReport:
    plan_id: str
    source_evaluation_id: str
    source_investigation_id: str
    dataset_fingerprint: str
    calibration_fingerprint: str
    engine_version: str
    execution_enabled: bool
    started_at_utc: str
    completed_at_utc: str
    recommendation_count: int
    skipped_insufficient_evidence: list[dict[str, Any]]
    recommendations: list[Recommendation]

    def to_dict(self) -> dict[str, Any]:
        return {
            "plan_id": self.plan_id,
            "source_evaluation_id": self.source_evaluation_id,
            "source_investigation_id": self.source_investigation_id,
            "dataset_fingerprint": self.dataset_fingerprint,
            "calibration_fingerprint": self.calibration_fingerprint,
            "engine_version": self.engine_version,
            "execution_enabled": self.execution_enabled,
            "started_at_utc": self.started_at_utc,
            "completed_at_utc": self.completed_at_utc,
            "recommendation_count": self.recommendation_count,
            "skipped_insufficient_evidence": self.skipped_insufficient_evidence,
            "recommendations": [r.to_dict() for r in self.recommendations],
        }

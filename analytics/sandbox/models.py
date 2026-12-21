"""Typed models, statuses, and constants for Phase 15 Offline Fixture Sandbox."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any

SANDBOX_ENGINE_VERSION = "1.0.0"
SANDBOX_LIVE_EXECUTION_ENABLED = False  # Hard-disabled: Option A offline read-only only
SANDBOX_OWNERSHIP_MARKER = ".driftmedic_sandbox_workspace.json"
SANDBOX_IDENTITY_DISCLAIMER = (
    "Local CLI identity (submitter_id, approver_id, executor_id, roles) is "
    "self-reported for offline workflow testing and is NOT real authentication "
    "or cryptographic tamper protection."
)


class SandboxStatus(str, Enum):
    SANDBOX_QUEUED = "SANDBOX_QUEUED"
    SANDBOX_RUNNING = "SANDBOX_RUNNING"
    POST_EXECUTION_VALIDATION = "POST_EXECUTION_VALIDATION"
    SANDBOX_VERIFIED = "SANDBOX_VERIFIED"
    SANDBOX_FAILED = "SANDBOX_FAILED"
    SANDBOX_ROLLED_BACK = "SANDBOX_ROLLED_BACK"


class SandboxError(RuntimeError):
    """Raised on isolation, policy, SoD, checksum, or sandbox execution failures."""


@dataclass(frozen=True)
class ArtifactRef:
    phase: str
    artifact_id: str
    path: str
    sha256: str
    size_bytes: int

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ArtifactBundleManifest:
    bundle_id: str
    evaluation_ref: ArtifactRef
    investigation_ref: ArtifactRef
    remediation_plan_ref: ArtifactRef
    dataset_fingerprint: str
    calibration_fingerprint: str
    checksum_integrity_note: str
    created_at_utc: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "bundle_id": self.bundle_id,
            "evaluation_ref": self.evaluation_ref.to_dict(),
            "investigation_ref": self.investigation_ref.to_dict(),
            "remediation_plan_ref": self.remediation_plan_ref.to_dict(),
            "dataset_fingerprint": self.dataset_fingerprint,
            "calibration_fingerprint": self.calibration_fingerprint,
            "checksum_integrity_note": self.checksum_integrity_note,
            "created_at_utc": self.created_at_utc,
        }


@dataclass(frozen=True)
class SandboxPolicyConfig:
    max_plan_age_hours: int = 168  # 7 days default TTL for offline testing
    require_distinct_identities: bool = True
    allowed_audit_actions: tuple[str, ...] = (
        "ACT_M1_INVESTIGATE_REVENUE_CONCENTRATION",
        "ACT_M2_AUDIT_QUANTITY_TRANSFORMATION",
        "ACT_M3_AUDIT_PRICE_SCALE_AND_PRECISION",
        "ACT_M4_REVIEW_WEEKDAY_KPI_VARIANCE",
        "ACT_M5_ESCALATE_CUSTOMER_ID_ATTRIBUTION",
    )
    allow_data_mutation: bool = False
    identity_disclaimer: str = SANDBOX_IDENTITY_DISCLAIMER


@dataclass(frozen=True)
class ValidationDelta:
    action_id: str
    monitor_id: str
    pre_checks: dict[str, Any]
    post_checks: dict[str, Any]
    data_modified: bool
    baseline_unchanged: bool
    decimal_precision_verified: bool | None = None
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class SandboxRunResult:
    sandbox_run_id: str
    bundle_id: str
    plan_id: str
    recommendation_id: str
    action_id: str
    monitor_id: str
    adapter_name: str
    status: SandboxStatus
    submitter_id: str
    approver_id: str
    executor_id: str
    approver_role: str
    idempotency_key: str
    workspace_dir: str
    data_modified: bool
    live_execution_enabled: bool
    action_execution_enabled: bool
    validation_delta: ValidationDelta
    audit_events: list[dict[str, Any]]
    identity_disclaimer: str
    engine_version: str = SANDBOX_ENGINE_VERSION

    def to_dict(self) -> dict[str, Any]:
        return {
            "sandbox_run_id": self.sandbox_run_id,
            "bundle_id": self.bundle_id,
            "plan_id": self.plan_id,
            "recommendation_id": self.recommendation_id,
            "action_id": self.action_id,
            "monitor_id": self.monitor_id,
            "adapter_name": self.adapter_name,
            "status": self.status.value,
            "submitter_id": self.submitter_id,
            "approver_id": self.approver_id,
            "executor_id": self.executor_id,
            "approver_role": self.approver_role,
            "idempotency_key": self.idempotency_key,
            "workspace_dir": self.workspace_dir,
            "data_modified": self.data_modified,
            "live_execution_enabled": self.live_execution_enabled,
            "action_execution_enabled": self.action_execution_enabled,
            "validation_delta": self.validation_delta.to_dict(),
            "audit_events": self.audit_events,
            "identity_disclaimer": self.identity_disclaimer,
            "engine_version": self.engine_version,
        }

"""Phase 17: Typed models, explicit state machine, and fail-closed feature flags."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any

from analytics.remediation.models import ACTION_EXECUTION_ENABLED
from analytics.sandbox.models import SANDBOX_LIVE_EXECUTION_ENABLED

ORCHESTRATOR_VERSION = "1.0.0"

# All live execution flags MUST remain hard-disabled in Phase 17 (mocked only).
SANDBOX_LIVE_READONLY_ENABLED = False
NEON_BRANCH_PROVISIONING_ENABLED = False
POSTGRES_LIVE_CONNECTION_ENABLED = False
DBT_LIVE_INVOCATION_ENABLED = False


def get_execution_flags() -> dict[str, bool]:
    return {
        "ACTION_EXECUTION_ENABLED": ACTION_EXECUTION_ENABLED,
        "SANDBOX_LIVE_EXECUTION_ENABLED": SANDBOX_LIVE_EXECUTION_ENABLED,
        "SANDBOX_LIVE_READONLY_ENABLED": SANDBOX_LIVE_READONLY_ENABLED,
        "NEON_BRANCH_PROVISIONING_ENABLED": NEON_BRANCH_PROVISIONING_ENABLED,
        "POSTGRES_LIVE_CONNECTION_ENABLED": POSTGRES_LIVE_CONNECTION_ENABLED,
        "DBT_LIVE_INVOCATION_ENABLED": DBT_LIVE_INVOCATION_ENABLED,
    }


class ExecutionRunStatus(str, Enum):
    CREATED = "CREATED"
    PREFLIGHT_PASSED = "PREFLIGHT_PASSED"
    ARTIFACTS_VERIFIED = "ARTIFACTS_VERIFIED"
    IDENTITY_VERIFIED = "IDENTITY_VERIFIED"
    APPROVAL_VERIFIED = "APPROVAL_VERIFIED"
    SANDBOX_PREPARED = "SANDBOX_PREPARED"
    MOCK_AUDIT_RUNNING = "MOCK_AUDIT_RUNNING"
    POST_VALIDATION_PASSED = "POST_VALIDATION_PASSED"
    CLEANUP_COMPLETED = "CLEANUP_COMPLETED"
    AUDIT_CLOSED = "AUDIT_CLOSED"
    # Failure / recovery / blocking states
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"
    FAILED = "FAILED"
    ROLLBACK_REQUIRED = "ROLLBACK_REQUIRED"
    CLEANUP_FAILED = "CLEANUP_FAILED"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
    SECURITY_BLOCKED = "SECURITY_BLOCKED"


ALLOWED_RUN_TRANSITIONS: dict[ExecutionRunStatus, frozenset[ExecutionRunStatus]] = {
    ExecutionRunStatus.CREATED: frozenset(
        {
            ExecutionRunStatus.PREFLIGHT_PASSED,
            ExecutionRunStatus.REJECTED,
            ExecutionRunStatus.EXPIRED,
            ExecutionRunStatus.INSUFFICIENT_EVIDENCE,
            ExecutionRunStatus.SECURITY_BLOCKED,
            ExecutionRunStatus.FAILED,
        }
    ),
    ExecutionRunStatus.PREFLIGHT_PASSED: frozenset(
        {
            ExecutionRunStatus.ARTIFACTS_VERIFIED,
            ExecutionRunStatus.SECURITY_BLOCKED,
            ExecutionRunStatus.FAILED,
        }
    ),
    ExecutionRunStatus.ARTIFACTS_VERIFIED: frozenset(
        {
            ExecutionRunStatus.IDENTITY_VERIFIED,
            ExecutionRunStatus.SECURITY_BLOCKED,
            ExecutionRunStatus.FAILED,
        }
    ),
    ExecutionRunStatus.IDENTITY_VERIFIED: frozenset(
        {
            ExecutionRunStatus.APPROVAL_VERIFIED,
            ExecutionRunStatus.REJECTED,
            ExecutionRunStatus.EXPIRED,
            ExecutionRunStatus.SECURITY_BLOCKED,
            ExecutionRunStatus.FAILED,
        }
    ),
    ExecutionRunStatus.APPROVAL_VERIFIED: frozenset(
        {
            ExecutionRunStatus.SANDBOX_PREPARED,
            ExecutionRunStatus.SECURITY_BLOCKED,
            ExecutionRunStatus.FAILED,
        }
    ),
    ExecutionRunStatus.SANDBOX_PREPARED: frozenset(
        {
            ExecutionRunStatus.MOCK_AUDIT_RUNNING,
            ExecutionRunStatus.ROLLBACK_REQUIRED,
            ExecutionRunStatus.SECURITY_BLOCKED,
            ExecutionRunStatus.FAILED,
        }
    ),
    ExecutionRunStatus.MOCK_AUDIT_RUNNING: frozenset(
        {
            ExecutionRunStatus.POST_VALIDATION_PASSED,
            ExecutionRunStatus.ROLLBACK_REQUIRED,
            ExecutionRunStatus.SECURITY_BLOCKED,
            ExecutionRunStatus.FAILED,
        }
    ),
    ExecutionRunStatus.POST_VALIDATION_PASSED: frozenset(
        {
            ExecutionRunStatus.CLEANUP_COMPLETED,
            ExecutionRunStatus.CLEANUP_FAILED,
            ExecutionRunStatus.FAILED,
        }
    ),
    ExecutionRunStatus.ROLLBACK_REQUIRED: frozenset(
        {
            ExecutionRunStatus.CLEANUP_COMPLETED,
            ExecutionRunStatus.CLEANUP_FAILED,
            ExecutionRunStatus.FAILED,
        }
    ),
    ExecutionRunStatus.CLEANUP_COMPLETED: frozenset(
        {
            ExecutionRunStatus.AUDIT_CLOSED,
            ExecutionRunStatus.FAILED,
        }
    ),
    ExecutionRunStatus.CLEANUP_FAILED: frozenset({ExecutionRunStatus.AUDIT_CLOSED}),
    ExecutionRunStatus.AUDIT_CLOSED: frozenset(),
    ExecutionRunStatus.REJECTED: frozenset(),
    ExecutionRunStatus.EXPIRED: frozenset(),
    ExecutionRunStatus.FAILED: frozenset(),
    ExecutionRunStatus.INSUFFICIENT_EVIDENCE: frozenset(),
    ExecutionRunStatus.SECURITY_BLOCKED: frozenset(),
}


class OrchestrationError(RuntimeError):
    """Raised on invalid orchestration state transition, preflight, or safety failure."""


@dataclass(frozen=True)
class ExecutionStep:
    from_status: str | None
    to_status: str
    actor: str
    reason: str
    timestamp_utc: str
    audit_event_sha256: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ExecutionFailure:
    stage: str
    error_type: str
    message: str
    timestamp_utc: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ExecutionVerification:
    bundle_verified: bool
    identity_verified: bool
    sod_verified: bool
    branch_target_verified: bool
    readonly_tx_verified: bool
    dbt_project_readonly_safe: bool
    post_audit_dq_passed: bool
    data_modified: bool
    baseline_unchanged: bool
    anomaly_corrected: bool = False  # Read-only audit never claims anomaly correction

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ExecutionReceipt:
    run_id: str
    idempotency_key: str
    bundle_id: str
    action_id: str
    monitor_id: str
    query_template_id: str
    dbt_selector: str
    mock_branch_id: str | None
    mock_branch_deleted: bool
    query_row_count: int
    dbt_exit_code: int | None
    executed_mode: str = "MOCKED_OFFLINE_READ_ONLY"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ExecutionContext:
    evaluation_path: str
    investigation_path: str
    remediation_plan_path: str
    bundle_path: str
    recommendation_id: str
    submitter_token: str
    approver_token: str
    executor_token: str


@dataclass
class ExecutionRun:
    run_id: str
    idempotency_key: str
    status: ExecutionRunStatus
    action_id: str
    monitor_id: str
    bundle_id: str
    dataset_fingerprint: str
    calibration_fingerprint: str
    submitter_identity: str | None = None
    approver_identity: str | None = None
    executor_identity: str | None = None
    steps: list[ExecutionStep] = field(default_factory=list)
    receipt: ExecutionReceipt | None = None
    verification: ExecutionVerification | None = None
    failure: ExecutionFailure | None = None
    flags: dict[str, bool] = field(default_factory=get_execution_flags)
    mocked_only: bool = True
    version: str = ORCHESTRATOR_VERSION

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "idempotency_key": self.idempotency_key,
            "status": self.status.value,
            "action_id": self.action_id,
            "monitor_id": self.monitor_id,
            "bundle_id": self.bundle_id,
            "dataset_fingerprint": self.dataset_fingerprint,
            "calibration_fingerprint": self.calibration_fingerprint,
            "submitter_identity": self.submitter_identity,
            "approver_identity": self.approver_identity,
            "executor_identity": self.executor_identity,
            "steps": [s.to_dict() for s in self.steps],
            "receipt": self.receipt.to_dict() if self.receipt else None,
            "verification": self.verification.to_dict() if self.verification else None,
            "failure": self.failure.to_dict() if self.failure else None,
            "flags": self.flags,
            "mocked_only": self.mocked_only,
            "version": self.version,
        }


@dataclass(frozen=True)
class ExecutionRunManifest:
    run_id: str
    idempotency_key: str
    status: str
    bundle_id: str
    action_id: str
    monitor_id: str
    dataset_fingerprint: str
    calibration_fingerprint: str
    audit_log_path: str
    audit_event_count: int
    mocked_only: bool
    flags: dict[str, bool]
    created_at_utc: str
    disclosure: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

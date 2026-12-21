"""Core data models, enums, and exception classes for Phase 10 fault injection."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any


class ExecutionStatus(str, Enum):
    """Lifecycle states for a fault-injection or control execution run."""

    PLANNED = "PLANNED"
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    VALIDATION_FAILED = "VALIDATION_FAILED"


class FaultInjectionError(RuntimeError):
    """Base error raised for catalogue, execution, replay, or oracle failures."""


class IsolationError(FaultInjectionError):
    """Raised when protected-path, traversal, or database isolation checks fail."""


@dataclass(frozen=True)
class ScenarioDefinition:
    """Validated Phase 9 fault or control scenario specification."""

    scenario_id: str
    scenario_name: str
    scenario_type: str
    fault_family: str
    injection_layer: str
    target_component: str
    injection_mechanism: str
    selection_strategy: dict[str, Any]
    ground_truth_label: str
    expected_root_cause: str
    expected_evidence: list[str]
    expected_metrics: list[dict[str, str]]
    unaffected_metrics: list[str]
    expected_business_impact: str
    expected_diagnosis: str
    expected_safe_remediation: str
    remediation_mode: str
    severity: str
    reproducibility: str
    validation_oracle: str
    isolation_requirement: dict[str, Any]
    confidence_criteria: str
    raw_definition: dict[str, Any] = field(repr=False)


@dataclass(frozen=True)
class IsolationContext:
    """Validated disposable workspace and baseline provenance for one run."""

    run_id: str
    workspace_dir: Path
    artifacts_dir: Path
    baseline_dir: Path
    baseline_fingerprint: dict[str, Any]
    execution_backend: str
    retain_artifacts: bool
    ownership_marker_path: Path


@dataclass(frozen=True)
class InjectorOutput:
    """Structured result produced by a single scenario injector or control."""

    selected_record_count: int
    selected_record_identifiers: list[dict[str, Any]]
    injection_parameters: dict[str, Any]
    injection_operations: list[dict[str, Any]]
    output_artifacts: list[dict[str, Any]]
    pre_injection_metrics: dict[str, Any]
    post_injection_metrics: dict[str, Any]
    expected_outcome: dict[str, Any]
    validation_results: dict[str, Any]


@dataclass(frozen=True)
class ScenarioExecutionResult:
    """Outcome returned by ScenarioRunner.run_scenario()."""

    run_id: str
    scenario_id: str
    execution_status: ExecutionStatus
    manifest_path: Path
    workspace_dir: Path | None
    manifest: dict[str, Any]

"""Typed data models, statuses, and exceptions for the Deterministic DQ Engine."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any


class DQStatus(str, Enum):
    """Explicit evaluation status for metrics, rules, and overall evaluations."""

    PASS = "PASS"
    FAIL = "FAIL"
    INFORMATIONAL = "INFORMATIONAL"
    DEFERRED = "DEFERRED"
    NOT_APPLICABLE = "NOT_APPLICABLE"


class Severity(str, Enum):
    """Severity levels for deterministic DQ rule results."""

    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class DQEngineError(RuntimeError):
    """Raised when DQ engine inputs, artifacts, or evaluation operations fail."""


APPROVED_DQ_GROUPS: tuple[tuple[int, str, str], ...] = (
    (1, "GROUP_1_COLUMN_NULL_RATES", "Column NULL rates and completeness"),
    (2, "GROUP_2_EXACT_AND_OVERLAP_DUPLICATES", "Exact and overlap duplicate rate"),
    (3, "GROUP_3_REPEATED_INVOICE_STOCKCODE", "Repeated (Invoice, StockCode) pairs"),
    (4, "GROUP_4_INVALID_QUANTITY", "Quantity validity"),
    (5, "GROUP_5_INVALID_PRICE", "Price validity"),
    (6, "GROUP_6_INVALID_DATE_AND_ID_FORMATS", "Date and identifier validity"),
    (7, "GROUP_7_SCHEMA_AND_INVOICE_CONSISTENCY", "Schema and invoice consistency"),
    (8, "GROUP_8_VOLUME_AND_MISSING_BATCH", "Volume, reconciliation and batch integrity"),
    (9, "GROUP_9_SIMULATED_FRESHNESS", "Simulated event and ingestion freshness"),
)

VALID_DQ_GROUP_IDS = frozenset(g[1] for g in APPROVED_DQ_GROUPS)


@dataclass(frozen=True)
class MetricObservation:
    """One measured (or deferred/not-applicable) DQ metric observation."""

    metric_id: str
    metric_group: str
    metric_name: str
    observed_value: Any
    expected_value: Any
    unit: str
    scope: str
    status: DQStatus
    evidence_reference: str | None = None

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["status"] = self.status.value
        return d


@dataclass(frozen=True)
class RuleResult:
    """Outcome of one deterministic DQ contract, invariant, or baseline rule."""

    rule_id: str
    metric_group: str
    rule_name: str
    status: DQStatus
    observed_value: Any
    expected_value: Any
    comparison_operator: str
    severity: Severity
    evidence: dict[str, Any]
    explanation: str

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["status"] = self.status.value
        d["severity"] = self.severity.value
        return d


@dataclass(frozen=True)
class EvaluationInput:
    """Provenance-rich, ground-truth-free input bundle consumed by the DQ engine."""

    input_kind: str  # "baseline" | "fault_run" | "artifact"
    dataset_fingerprint: str
    source_path: str
    run_id: str | None
    provenance_scenario_id: str | None  # Provenance ONLY — never used to branch rules
    artifacts_by_role: dict[str, dict[str, Any]]
    raw_headers_expected: tuple[str, ...]
    input_file_fingerprints: list[dict[str, Any]]
    baseline_reference_dir: Path | None = None
    extra_context: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class EvaluationSummary:
    """Complete deterministic evaluation output produced by DQEvaluator."""

    evaluation_id: str
    run_id: str | None
    dataset_fingerprint: str
    ruleset_fingerprint: str
    engine_version: str
    started_at_utc: str
    completed_at_utc: str
    overall_status: DQStatus
    metrics: list[MetricObservation]
    rule_results: list[RuleResult]
    findings_summary: dict[str, Any]
    deferred_groups: list[str]
    informational_results: list[dict[str, Any]]
    evidence_artifacts: list[dict[str, Any]]
    provenance: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "evaluation_id": self.evaluation_id,
            "run_id": self.run_id,
            "dataset_fingerprint": self.dataset_fingerprint,
            "ruleset_fingerprint": self.ruleset_fingerprint,
            "engine_version": self.engine_version,
            "started_at_utc": self.started_at_utc,
            "completed_at_utc": self.completed_at_utc,
            "overall_status": self.overall_status.value,
            "metrics": [m.to_dict() for m in self.metrics],
            "rule_results": [r.to_dict() for r in self.rule_results],
            "findings_summary": self.findings_summary,
            "deferred_groups": self.deferred_groups,
            "informational_results": self.informational_results,
            "evidence_artifacts": self.evidence_artifacts,
            "provenance": self.provenance,
        }

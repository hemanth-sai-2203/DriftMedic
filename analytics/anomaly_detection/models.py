"""Typed data models and enums for Phase 12 Statistical Anomaly Detection."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any

ANOMALY_ENGINE_VERSION = "1.0.0"

APPROVED_MONITOR_FAMILIES: tuple[tuple[str, str], ...] = (
    ("M1_INVOICE_REVENUE_DISTRIBUTION", "Invoice revenue distribution and top-1 concentration"),
    ("M2_QUANTITY_DISTRIBUTION", "VALID_SALE quantity distribution"),
    ("M3_UNIT_PRICE_DISTRIBUTION", "VALID_SALE unit-price distribution"),
    ("M4_WEEKDAY_ROBUST_KPI", "Weekday-aware robust daily KPI deviations"),
    ("M5_CUSTOMER_ID_NULL_RATE", "Canonical Customer ID NULL-rate proportion monitor"),
)


class AnomalyStatus(str, Enum):
    NORMAL = "NORMAL"
    ANOMALY = "ANOMALY"
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"
    DEFERRED = "DEFERRED"
    NOT_APPLICABLE = "NOT_APPLICABLE"


class Severity(str, Enum):
    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class AnomalyEngineError(RuntimeError):
    """Raised when anomaly detection inputs, calibration, or evaluation fail."""


@dataclass(frozen=True)
class MonitorObservation:
    monitor_id: str
    monitor_name: str
    monitor_family: str
    metric_name: str
    observed_value: Any
    baseline_value: Any
    deviation: Any
    score: float | None
    score_type: str
    threshold: Any
    unit: str
    observation_period: str
    baseline_period: str
    sample_size: int
    minimum_sample_size: int
    status: AnomalyStatus
    evidence_reference: str | None = None

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["status"] = self.status.value
        return d


@dataclass(frozen=True)
class CalibrationRecord:
    calibration_id: str
    monitor_id: str
    training_period: str
    calibration_period: str
    sample_size: int
    method: str
    parameters: dict[str, Any]
    thresholds: dict[str, Any]
    minimum_sample_size: int
    fallback_method: str
    calibration_fingerprint: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class AnomalyResult:
    anomaly_id: str
    evaluation_id: str
    monitor_id: str
    metric_name: str
    status: AnomalyStatus
    severity: Severity
    observed_value: Any
    baseline_value: Any
    deviation: Any
    score: float | None
    threshold: Any
    evidence: dict[str, Any]
    explanation: str
    limitations: str

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["status"] = self.status.value
        d["severity"] = self.severity.value
        return d


@dataclass(frozen=True)
class EvaluationSummary:
    evaluation_id: str
    dataset_fingerprint: str
    calibration_fingerprint: str
    ruleset_or_detector_version: str
    started_at_utc: str
    completed_at_utc: str
    overall_status: AnomalyStatus
    monitor_results: list[MonitorObservation]
    anomalies: list[AnomalyResult]
    insufficient_data: list[dict[str, Any]]
    informational_results: list[dict[str, Any]]
    evidence_artifacts: list[dict[str, Any]]
    provenance: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "evaluation_id": self.evaluation_id,
            "dataset_fingerprint": self.dataset_fingerprint,
            "calibration_fingerprint": self.calibration_fingerprint,
            "ruleset_or_detector_version": self.ruleset_or_detector_version,
            "started_at_utc": self.started_at_utc,
            "completed_at_utc": self.completed_at_utc,
            "overall_status": self.overall_status.value,
            "monitor_results": [m.to_dict() for m in self.monitor_results],
            "anomalies": [a.to_dict() for a in self.anomalies],
            "insufficient_data": self.insufficient_data,
            "informational_results": self.informational_results,
            "evidence_artifacts": self.evidence_artifacts,
            "provenance": self.provenance,
        }

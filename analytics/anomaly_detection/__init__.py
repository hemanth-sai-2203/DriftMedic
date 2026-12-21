"""DriftMedic Phase 12 — Statistical and ML Anomaly Detection.

Offline, CPU-friendly, explainable statistical monitoring complementing Phase 11
deterministic DQ checks. Strictly free of temporal leakage and ground-truth
leakage.
"""

from analytics.anomaly_detection.evaluator import AnomalyEvaluator
from analytics.anomaly_detection.models import (
    ANOMALY_ENGINE_VERSION,
    AnomalyEngineError,
    AnomalyResult,
    AnomalyStatus,
    CalibrationRecord,
    EvaluationSummary,
    MonitorObservation,
    Severity,
)

__all__ = [
    "ANOMALY_ENGINE_VERSION",
    "AnomalyEngineError",
    "AnomalyEvaluator",
    "AnomalyResult",
    "AnomalyStatus",
    "CalibrationRecord",
    "EvaluationSummary",
    "MonitorObservation",
    "Severity",
]

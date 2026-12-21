"""DriftMedic Phase 11 — Deterministic Data Quality Engine.

Offline, read-only, deterministic DQ evaluation engine implementing the nine
approved Phase 8 metric groups, contract/invariant rules, clean-baseline
comparisons, evidence artifacts, and deterministic JSON/Markdown reports.
"""

from analytics.dq_engine.evaluator import DQEvaluator
from analytics.dq_engine.models import (
    DQEngineError,
    DQStatus,
    EvaluationSummary,
    MetricObservation,
    RuleResult,
    Severity,
)

ENGINE_VERSION = "1.0.0"

__all__ = [
    "DQEngineError",
    "DQEvaluator",
    "DQStatus",
    "ENGINE_VERSION",
    "EvaluationSummary",
    "MetricObservation",
    "RuleResult",
    "Severity",
]

"""Typed data models for Phase 13 Anomaly Root-Cause Analysis and Data Lineage."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any


class FindingCertainty(str, Enum):
    """Strict epistemic classification preventing speculative causal claims."""

    DIRECTLY_OBSERVED_EVIDENCE = "DIRECTLY_OBSERVED_EVIDENCE"
    STATISTICALLY_SUPPORTED_EXPLANATION = "STATISTICALLY_SUPPORTED_EXPLANATION"
    POSSIBLE_CONTRIBUTING_FACTOR = "POSSIBLE_CONTRIBUTING_FACTOR"
    UNKNOWN_OR_UNVERIFIED = "UNKNOWN_OR_UNVERIFIED"


class RootCauseEngineError(RuntimeError):
    """Raised when Phase 13 input reports, lineage, or analysis fail."""


@dataclass(frozen=True)
class LineageNode:
    node_id: str
    layer: str
    name: str
    artifact_ref: str | None
    columns: list[str]
    verified: bool = True
    availability: str = "AVAILABLE"  # AVAILABLE | UNAVAILABLE | DEFERRED

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class LineageEdge:
    source_id: str
    target_id: str
    transformation: str
    verified: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class LineageGraph:
    target_monitor_id: str
    target_metric_name: str
    nodes: list[LineageNode]
    edges: list[LineageEdge]
    complete: bool
    unavailable_segments: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "target_monitor_id": self.target_monitor_id,
            "target_metric_name": self.target_metric_name,
            "nodes": [n.to_dict() for n in self.nodes],
            "edges": [e.to_dict() for e in self.edges],
            "complete": self.complete,
            "unavailable_segments": self.unavailable_segments,
        }


@dataclass(frozen=True)
class RootCauseExplanation:
    explanation_id: str
    anomaly_id: str | None
    monitor_id: str
    metric_name: str
    status: str
    severity: str
    observed_value: Any
    baseline_value: Any
    score: float | None
    threshold: Any
    evaluation_period: str
    baseline_period: str
    summary: str
    directly_observed_evidence: list[dict[str, Any]]
    statistically_supported_explanations: list[str]
    possible_contributing_factors: list[str]
    unknown_or_unverified_causes: list[str]
    lineage: LineageGraph
    certainty_level: FindingCertainty

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["certainty_level"] = self.certainty_level.value
        d["lineage"] = self.lineage.to_dict()
        return d


@dataclass(frozen=True)
class InvestigationReport:
    investigation_id: str
    source_evaluation_id: str
    dataset_fingerprint: str
    calibration_fingerprint: str
    engine_version: str
    started_at_utc: str
    completed_at_utc: str
    source_overall_status: str
    explanation_count: int
    explanations: list[RootCauseExplanation]
    insufficient_data_notes: list[str]
    provenance: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "investigation_id": self.investigation_id,
            "source_evaluation_id": self.source_evaluation_id,
            "dataset_fingerprint": self.dataset_fingerprint,
            "calibration_fingerprint": self.calibration_fingerprint,
            "engine_version": self.engine_version,
            "started_at_utc": self.started_at_utc,
            "completed_at_utc": self.completed_at_utc,
            "source_overall_status": self.source_overall_status,
            "explanation_count": self.explanation_count,
            "explanations": [e.to_dict() for e in self.explanations],
            "insufficient_data_notes": self.insufficient_data_notes,
            "provenance": self.provenance,
        }

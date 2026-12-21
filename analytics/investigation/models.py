"""Typed models and LangGraph state schema for bounded incident investigation."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any, TypedDict


class InvestigationStatus(str, Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    INTERRUPTED = "INTERRUPTED"
    COMPLETED = "COMPLETED"
    INCONCLUSIVE = "INCONCLUSIVE"
    FAILED = "FAILED"


@dataclass
class ToolCallRecord:
    tool_name: str
    arguments: dict[str, Any]
    status: str  # "OK" | "ERROR" | "BLOCKED"
    result_summary: str
    error_message: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class NarrativeResponse:
    summary: str
    cited_evidence_ids: list[str] = field(default_factory=list)
    unresolved_questions: list[str] = field(default_factory=list)
    provider: str = "deterministic_fallback"
    model: str = "none"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class InvestigationResult:
    thread_id: str
    incident_id: str
    status: InvestigationStatus
    analysis_id: str | None
    analysis_status: str | None
    leading_candidate_id: str | None
    narrative: str
    cited_evidence_ids: list[str]
    invalid_citations: list[str]
    unresolved_questions: list[str]
    tool_calls: list[ToolCallRecord]
    iteration_count: int
    checkpoint_backend: str
    error_message: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "thread_id": self.thread_id,
            "incident_id": self.incident_id,
            "status": self.status.value,
            "analysis_id": self.analysis_id,
            "analysis_status": self.analysis_status,
            "leading_candidate_id": self.leading_candidate_id,
            "narrative": self.narrative,
            "cited_evidence_ids": list(self.cited_evidence_ids),
            "invalid_citations": list(self.invalid_citations),
            "unresolved_questions": list(self.unresolved_questions),
            "tool_calls": [tc.to_dict() for tc in self.tool_calls],
            "iteration_count": self.iteration_count,
            "checkpoint_backend": self.checkpoint_backend,
            "error_message": self.error_message,
        }


class InvestigationState(TypedDict, total=False):
    thread_id: str
    incident_id: str
    include_dbt_lineage: bool
    actor: str
    max_iterations: int
    max_tool_calls: int
    max_duration_seconds: float
    started_at_monotonic: float

    current_step: str
    iteration_count: int
    status: str

    incident: dict[str, Any] | None
    evidence_items: list[dict[str, Any]]
    valid_evidence_ids: list[str]
    missing_info: list[str]
    lineage_summary: dict[str, Any] | None
    blast_radius_reports: list[dict[str, Any]]
    rca_report: dict[str, Any] | None
    analysis_id: str | None

    tool_calls: list[dict[str, Any]]
    narrative: str
    cited_evidence_ids: list[str]
    invalid_citations: list[str]
    unresolved_questions: list[str]
    error_message: str | None

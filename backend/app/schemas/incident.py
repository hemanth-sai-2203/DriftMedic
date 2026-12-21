"""Typed Pydantic v2 schemas for DriftMedic Incident Management API."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from backend.app.models.incident import IncidentSeverity, IncidentStatus


class IncidentCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=255)
    description: str = Field(default="")
    source_pipeline: str = Field(..., min_length=1, max_length=128)
    severity: IncidentSeverity = IncidentSeverity.MEDIUM
    priority: int = Field(default=3, ge=1, le=5)
    external_id: str | None = Field(default=None, max_length=128)
    first_observed_at: datetime | None = None
    last_observed_at: datetime | None = None
    actor: str = Field(default="api_user", max_length=128)


class IncidentUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = None
    severity: IncidentSeverity | None = None
    priority: int | None = Field(default=None, ge=1, le=5)
    actor: str = Field(default="api_user", max_length=128)


class IncidentTransitionRequest(BaseModel):
    target_status: IncidentStatus
    actor: str = Field(..., min_length=1, max_length=128)
    reason: str = Field(..., min_length=1, max_length=500)


class EvidenceCreate(BaseModel):
    evidence_key: str = Field(..., min_length=1, max_length=255)
    evidence_source: str = Field(..., pattern="^(phase11_dq|phase12_anomaly|phase13_lineage)$")
    evidence_type: str = Field(..., min_length=1, max_length=64)
    reference_id: str = Field(..., min_length=1, max_length=128)
    relation_name: str | None = Field(default=None, max_length=128)
    column_name: str | None = Field(default=None, max_length=128)
    payload: dict[str, Any]
    provenance: dict[str, Any] = Field(default_factory=dict)
    actor: str = Field(default="api_user", max_length=128)


class AnalyzeRequest(BaseModel):
    include_dbt_lineage: bool = True
    actor: str = Field(default="api_user", max_length=128)


class IncidentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    external_id: str | None
    title: str
    description: str
    source_pipeline: str
    severity: str
    priority: int
    status: str
    first_observed_at: datetime | None
    last_observed_at: datetime | None
    created_at: datetime
    updated_at: datetime
    resolved_at: datetime | None
    closed_at: datetime | None


class IncidentListResponse(BaseModel):
    items: list[IncidentResponse]
    total: int
    offset: int
    limit: int


class EvidenceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    incident_id: str
    evidence_key: str
    evidence_source: str
    evidence_type: str
    reference_id: str
    relation_name: str | None
    column_name: str | None
    payload: dict[str, Any]
    provenance: dict[str, Any]
    recorded_at: datetime


class AnalysisResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    incident_id: str
    version: int
    engine_version: str
    analysis_status: str
    leading_candidate_id: str | None
    source_vs_transformation: str
    confidence_category: str
    report_json: dict[str, Any]
    evidence_ids: list[str]
    created_at: datetime


class EventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    incident_id: str
    event_type: str
    previous_status: str | None
    new_status: str | None
    actor: str
    event_metadata: dict[str, Any]
    recorded_at: datetime


class InvestigateRequest(BaseModel):
    include_dbt_lineage: bool = True
    actor: str = Field(default="api_user", max_length=128)
    thread_id: str | None = Field(default=None, max_length=128)


class InvestigationResumeRequest(BaseModel):
    actor: str = Field(default="api_user", max_length=128)


class InvestigationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    incident_id: str
    thread_id: str
    status: str
    analysis_id: str | None
    leading_candidate_id: str | None
    narrative: str
    cited_evidence_ids: list[str]
    invalid_citations: list[str]
    unresolved_questions: list[str]
    tool_calls: list[dict[str, Any]]
    iteration_count: int
    checkpoint_backend: str
    error_message: str | None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None

"""Strict Pydantic schemas for the public Interactive Lab APIs."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class DemoScenarioInfo(BaseModel):
    """Public metadata for an allowlisted Interactive Lab scenario (no ground truth)."""

    model_config = ConfigDict(extra="forbid")

    scenario_id: str
    name: str
    short_description: str
    category: str
    scenario_type: Literal["FAULT", "CONTROL"]
    injection_layer: str
    remediation_mode: str
    analytical_areas: list[str]
    availability_status: Literal["AVAILABLE"] = "AVAILABLE"


class DemoRunRequest(BaseModel):
    """Request body for POST /api/v1/demo/runs."""

    model_config = ConfigDict(extra="forbid")

    scenario_id: str = Field(..., min_length=2, max_length=16, pattern=r"^[A-Za-z0-9]+$")


class DemoRuleFinding(BaseModel):
    rule_id: str
    metric_group: str
    rule_name: str
    status: str
    severity: str
    observed_value: Any
    expected_value: Any
    comparison_operator: str
    explanation: str


class DemoMonitorFinding(BaseModel):
    monitor_id: str
    monitor_name: str
    metric_name: str
    status: str
    observed_value: Any
    baseline_value: Any
    deviation: Any
    score: Any
    score_type: str
    threshold: Any
    sample_size: int
    min_required_sample_size: int
    explanation: str | None = None


class DemoRCACandidate(BaseModel):
    candidate_id: str
    title: str
    fault_origin: str
    score: float
    confidence: str
    relation: str | None = None
    column: str | None = None
    supporting_evidence_ids: list[str]
    contradicting_evidence_ids: list[str]
    lineage_summary: str
    rationale: str


class DemoRunResult(BaseModel):
    """Structured output returned by DemoRunService (never a production incident)."""

    run_id: str
    scenario_id: str
    scenario_name: str
    scenario_type: Literal["FAULT", "CONTROL"]
    injection_layer: str
    execution_status: Literal["COMPLETED", "FAILED"]
    started_at_utc: str
    completed_at_utc: str
    duration_ms: float
    data_provenance: dict[str, Any]
    baseline_metrics: dict[str, Any]
    observed_metrics: dict[str, Any]
    dq_overall_status: str
    dq_rules: list[DemoRuleFinding]
    statistical_monitors: list[DemoMonitorFinding]
    rca_status: str
    rca_summary: str
    rca_source_vs_transformation: str
    rca_candidates: list[DemoRCACandidate]
    affected_models: list[str]
    affected_columns: list[str]
    lineage_links: list[dict[str, str]]
    warnings: list[str]
    unsupported_or_deferred: list[str]
    ephemeral_cache_notice: str = (
        "This result is computed on a compact synthetic fixture and cached in "
        "process-local memory (max 100 entries, 1h TTL). It is NOT a production "
        "detection or a permanent incident record."
    )


class DemoPatchValidateRequest(BaseModel):
    """Stateless candidate SQL patch validation request (no original_content trusted)."""

    model_config = ConfigDict(extra="forbid")

    relative_path: str = Field(..., min_length=1, max_length=256)
    proposed_content: str = Field(..., min_length=1, max_length=32768)


class DemoPatchValidateResponse(BaseModel):
    valid: bool
    relative_path: str
    patch_hash: str | None = None
    risk_level: str
    unified_diff: str
    destructive_findings: list[str]
    masking_warnings: list[str]
    errors: list[str]
    sql_executed: bool = False
    filesystem_modified: bool = False
    notice: str = (
        "Stateless SQLGlot AST validation only. Candidate SQL was NOT executed, "
        "no files were written, and no Neon branch or GitHub action was triggered."
    )

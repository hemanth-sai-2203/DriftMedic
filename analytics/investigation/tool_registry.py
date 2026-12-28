"""Bounded allowlisted tool registry backed by real Phase 11-15 implementations."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from analytics.lineage.blast_radius import calculate_blast_radius
from analytics.lineage.graph import build_project_lineage
from analytics.investigation.models import ToolCallRecord
from analytics.observability.logging import redact_string
from backend.app.models.incident import IncidentAnalysis, IncidentEvidence
from backend.app.services import incident_service as svc

INVESTIGATION_TOOL_ALLOWLIST: frozenset[str] = frozenset(
    {
        "get_incident",
        "list_incident_evidence",
        "list_incident_analyses",
        "get_analysis_report",
        "build_dbt_lineage_summary",
        "calculate_column_blast_radius",
        "run_deterministic_rca",
    }
)


def _incident_to_dict(inc: Any) -> dict[str, Any]:
    return {
        "id": inc.id,
        "external_id": inc.external_id,
        "title": inc.title,
        "description": inc.description,
        "source_pipeline": inc.source_pipeline,
        "severity": inc.severity,
        "priority": inc.priority,
        "status": inc.status,
    }


def _evidence_to_dict(ev: IncidentEvidence) -> dict[str, Any]:
    return {
        "id": ev.id,
        "evidence_key": ev.evidence_key,
        "evidence_source": ev.evidence_source,
        "evidence_type": ev.evidence_type,
        "reference_id": ev.reference_id,
        "relation_name": ev.relation_name,
        "column_name": ev.column_name,
        "payload": ev.payload,
        "provenance": ev.provenance,
    }


def _analysis_to_dict(row: IncidentAnalysis) -> dict[str, Any]:
    return {
        "id": row.id,
        "incident_id": row.incident_id,
        "version": row.version,
        "engine_version": row.engine_version,
        "analysis_status": row.analysis_status,
        "leading_candidate_id": row.leading_candidate_id,
        "source_vs_transformation": row.source_vs_transformation,
        "confidence_category": row.confidence_category,
        "report_json": row.report_json,
        "evidence_ids": list(row.evidence_ids or []),
    }


class InvestigationToolkit:
    """Real tool implementations reusing Phase 13, 14, and 15 services."""

    def __init__(
        self,
        db_session_factory: Callable[[], Session],
        dbt_project_dir: str | Path = "analytics/dbt",
    ) -> None:
        self._db_session_factory = db_session_factory
        self._dbt_project_dir = Path(dbt_project_dir)

    def get_incident(self, incident_id: str) -> dict[str, Any]:
        with self._db_session_factory() as db:
            return _incident_to_dict(svc.get_incident(db, incident_id))

    def list_incident_evidence(self, incident_id: str) -> list[dict[str, Any]]:
        with self._db_session_factory() as db:
            svc.get_incident(db, incident_id)
            rows = (
                db.execute(
                    select(IncidentEvidence)
                    .where(IncidentEvidence.incident_id == incident_id)
                    .order_by(IncidentEvidence.recorded_at.asc())
                )
                .scalars()
                .all()
            )
            return [_evidence_to_dict(r) for r in rows]

    def list_incident_analyses(self, incident_id: str) -> list[dict[str, Any]]:
        with self._db_session_factory() as db:
            svc.get_incident(db, incident_id)
            rows = (
                db.execute(
                    select(IncidentAnalysis)
                    .where(IncidentAnalysis.incident_id == incident_id)
                    .order_by(IncidentAnalysis.version.asc())
                )
                .scalars()
                .all()
            )
            return [_analysis_to_dict(r) for r in rows]

    def get_analysis_report(self, incident_id: str, analysis_id: str) -> dict[str, Any]:
        with self._db_session_factory() as db:
            row = db.execute(
                select(IncidentAnalysis).where(
                    IncidentAnalysis.incident_id == incident_id,
                    IncidentAnalysis.id == analysis_id,
                )
            ).scalar_one_or_none()
            if row is None:
                raise svc.NotFoundError(
                    f"Analysis '{analysis_id}' not found for incident '{incident_id}'."
                )
            return _analysis_to_dict(row)

    def build_dbt_lineage_summary(self) -> dict[str, Any]:
        if not (self._dbt_project_dir / "dbt_project.yml").is_file():
            raise FileNotFoundError(f"dbt project not found at '{self._dbt_project_dir}'.")
        graph = build_project_lineage(self._dbt_project_dir)
        return {
            "model_count": len(graph.model_nodes),
            "model_edge_count": len(graph.model_edges),
            "column_node_count": len(graph.column_nodes),
            "column_edge_count": len(graph.column_edges),
            "relations": sorted(graph.model_nodes.keys()),
        }

    def calculate_column_blast_radius(self, relation_name: str, column_name: str) -> dict[str, Any]:
        if not (self._dbt_project_dir / "dbt_project.yml").is_file():
            raise FileNotFoundError(f"dbt project not found at '{self._dbt_project_dir}'.")
        graph = build_project_lineage(self._dbt_project_dir)
        report = calculate_blast_radius(graph, relation=relation_name, column=column_name)
        return report.to_dict() if hasattr(report, "to_dict") else {
            "source_relation": relation_name,
            "source_column": column_name,
            "impacted_models": list(getattr(report, "impacted_models", [])),
            "impacted_columns": list(getattr(report, "impacted_columns", [])),
        }

    def run_deterministic_rca(
        self,
        incident_id: str,
        *,
        include_dbt_lineage: bool = True,
        actor: str = "investigation_agent",
    ) -> dict[str, Any]:
        with self._db_session_factory() as db:
            dbt_dir = str(self._dbt_project_dir) if include_dbt_lineage else None
            analysis = svc.run_and_persist_analysis(
                db, incident_id, actor=actor, dbt_project_dir=dbt_dir
            )
            return _analysis_to_dict(analysis)

    def dispatch(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        *,
        existing_calls: list[dict[str, Any]],
        max_tool_calls: int,
    ) -> tuple[Any, ToolCallRecord]:
        """Enforce tool allowlist and max-tool-call limit before executing."""
        if tool_name not in INVESTIGATION_TOOL_ALLOWLIST:
            rec = ToolCallRecord(
                tool_name=tool_name,
                arguments=dict(arguments),
                status="BLOCKED",
                result_summary="Tool rejected by allowlist.",
                error_message=f"Tool '{tool_name}' is not in INVESTIGATION_TOOL_ALLOWLIST.",
            )
            return None, rec
        if len(existing_calls) >= max_tool_calls:
            rec = ToolCallRecord(
                tool_name=tool_name,
                arguments=dict(arguments),
                status="BLOCKED",
                result_summary="Tool call limit exceeded.",
                error_message=f"Exceeded max_tool_calls ({max_tool_calls}).",
            )
            return None, rec

        try:
            fn = getattr(self, tool_name)
            result = fn(**arguments)
            summary = "OK"
            if isinstance(result, list):
                summary = f"Returned {len(result)} item(s)."
            elif isinstance(result, dict):
                summary = f"Returned object with keys: {', '.join(sorted(result.keys())[:6])}."
            rec = ToolCallRecord(
                tool_name=tool_name,
                arguments=dict(arguments),
                status="OK",
                result_summary=summary,
            )
            return result, rec
        except Exception as exc:
            rec = ToolCallRecord(
                tool_name=tool_name,
                arguments=dict(arguments),
                status="ERROR",
                result_summary="Tool execution failed.",
                error_message=redact_string(str(exc)),
            )
            return None, rec

"""Service layer connecting FastAPI incident API to Phase 16 LangGraph investigation."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Callable

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from analytics.investigation.config import get_investigation_config
from analytics.investigation.gemini_client import InvestigationAssistant
from analytics.investigation.models import InvestigationStatus
from analytics.investigation.tool_registry import InvestigationToolkit
from analytics.investigation.workflow import run_investigation
from analytics.observability.logging import redact_string
from analytics.observability.metrics import DEFAULT_METRICS
from backend.app.core.config import get_settings
from backend.app.models.incident import IncidentInvestigation
from backend.app.services import incident_service as inc_svc


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def run_and_persist_investigation(
    db: Session,
    incident_id: str,
    *,
    db_session_factory: Callable[[], Session],
    include_dbt_lineage: bool = True,
    actor: str = "api_user",
    thread_id: str | None = None,
    assistant: InvestigationAssistant | None = None,
    checkpointer=None,
) -> IncidentInvestigation:
    """Run the bounded Phase 16 investigation workflow and persist its outcome.

    Does NOT automatically resolve the incident.
    """
    inc = inc_svc.get_incident(db, incident_id)
    settings = get_settings()
    cfg = get_investigation_config()
    toolkit = InvestigationToolkit(
        db_session_factory=db_session_factory,
        dbt_project_dir=settings.dbt_project_dir,
    )

    result = run_investigation(
        incident_id=inc.id,
        toolkit=toolkit,
        assistant=assistant,
        config=cfg,
        include_dbt_lineage=include_dbt_lineage,
        actor=actor,
        thread_id=thread_id,
        checkpointer=checkpointer,
    )

    now = _utc_now()
    row = IncidentInvestigation(
        incident_id=inc.id,
        thread_id=result.thread_id,
        status=result.status.value,
        analysis_id=result.analysis_id,
        leading_candidate_id=result.leading_candidate_id,
        narrative=result.narrative,
        cited_evidence_ids=list(result.cited_evidence_ids),
        invalid_citations=list(result.invalid_citations),
        unresolved_questions=list(result.unresolved_questions),
        tool_calls=[tc.to_dict() for tc in result.tool_calls],
        iteration_count=result.iteration_count,
        checkpoint_backend=result.checkpoint_backend,
        error_message=redact_string(result.error_message) if result.error_message else None,
        completed_at=(
            now
            if result.status
            in (
                InvestigationStatus.COMPLETED,
                InvestigationStatus.INCONCLUSIVE,
                InvestigationStatus.FAILED,
            )
            else None
        ),
    )
    db.add(row)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise inc_svc.ConflictError(
            f"Investigation thread_id '{result.thread_id}' already exists."
        ) from exc

    inc_svc._record_event(
        db,
        incident_id=inc.id,
        event_type="INVESTIGATION_RECORDED",
        actor=actor,
        metadata={
            "thread_id": result.thread_id,
            "investigation_status": result.status.value,
            "analysis_id": result.analysis_id,
            "checkpoint_backend": result.checkpoint_backend,
        },
    )
    db.commit()
    db.refresh(row)
    DEFAULT_METRICS.investigations_total.labels(status=result.status.value).inc()
    for tc in result.tool_calls:
        DEFAULT_METRICS.investigation_tool_calls_total.labels(
            tool_name=tc.tool_name, status=tc.status
        ).inc()
    return row


def list_investigations(db: Session, incident_id: str) -> list[IncidentInvestigation]:
    inc_svc.get_incident(db, incident_id)
    return list(
        db.execute(
            select(IncidentInvestigation)
            .where(IncidentInvestigation.incident_id == incident_id)
            .order_by(IncidentInvestigation.created_at.asc())
        )
        .scalars()
        .all()
    )


def get_investigation(
    db: Session, incident_id: str, investigation_id: str
) -> IncidentInvestigation:
    row = db.execute(
        select(IncidentInvestigation).where(
            IncidentInvestigation.incident_id == incident_id,
            IncidentInvestigation.id == investigation_id,
        )
    ).scalar_one_or_none()
    if row is None:
        raise inc_svc.NotFoundError(
            f"Investigation '{investigation_id}' not found for incident '{incident_id}'."
        )
    return row

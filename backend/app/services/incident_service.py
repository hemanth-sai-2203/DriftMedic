"""Incident lifecycle management, evidence persistence, and RCA orchestration service."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from analytics.observability.metrics import DEFAULT_METRICS
from backend.app.integrations.analytics_adapter import run_deterministic_rca
from backend.app.models.incident import (
    Incident,
    IncidentAnalysis,
    IncidentEvidence,
    IncidentEvent,
    IncidentStatus,
)
from backend.app.schemas.incident import (
    EvidenceCreate,
    IncidentCreate,
    IncidentTransitionRequest,
    IncidentUpdate,
)

ALLOWED_INCIDENT_TRANSITIONS: dict[IncidentStatus, frozenset[IncidentStatus]] = {
    IncidentStatus.OPEN: frozenset({IncidentStatus.INVESTIGATING, IncidentStatus.CLOSED}),
    IncidentStatus.INVESTIGATING: frozenset(
        {IncidentStatus.ROOT_CAUSE_IDENTIFIED, IncidentStatus.RESOLVED, IncidentStatus.CLOSED}
    ),
    IncidentStatus.ROOT_CAUSE_IDENTIFIED: frozenset(
        {IncidentStatus.INVESTIGATING, IncidentStatus.RESOLVED, IncidentStatus.CLOSED}
    ),
    IncidentStatus.RESOLVED: frozenset({IncidentStatus.CLOSED, IncidentStatus.OPEN}),
    IncidentStatus.CLOSED: frozenset({IncidentStatus.OPEN}),
}


class IncidentServiceError(RuntimeError):
    """Base service exception mapped to clean HTTP status codes."""


class NotFoundError(IncidentServiceError):
    pass


class ConflictError(IncidentServiceError):
    pass


class InvalidTransitionError(IncidentServiceError):
    pass


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _record_event(
    db: Session,
    *,
    incident_id: str,
    event_type: str,
    actor: str,
    previous_status: str | None = None,
    new_status: str | None = None,
    metadata: dict | None = None,
) -> IncidentEvent:
    ev = IncidentEvent(
        incident_id=incident_id,
        event_type=event_type,
        previous_status=previous_status,
        new_status=new_status,
        actor=actor,
        event_metadata=metadata or {},
    )
    db.add(ev)
    return ev


def get_incident(db: Session, incident_id: str) -> Incident:
    inc = db.get(Incident, incident_id)
    if inc is None:
        raise NotFoundError(f"Incident '{incident_id}' not found.")
    return inc


def create_incident(db: Session, payload: IncidentCreate) -> Incident:
    inc = Incident(
        external_id=payload.external_id,
        title=payload.title,
        description=payload.description,
        source_pipeline=payload.source_pipeline,
        severity=payload.severity.value,
        priority=payload.priority,
        status=IncidentStatus.OPEN.value,
        first_observed_at=payload.first_observed_at,
        last_observed_at=payload.last_observed_at,
    )
    db.add(inc)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError(
            f"Incident with external_id '{payload.external_id}' already exists."
        ) from exc

    _record_event(
        db,
        incident_id=inc.id,
        event_type="INCIDENT_CREATED",
        actor=payload.actor,
        new_status=inc.status,
        metadata={"severity": inc.severity, "priority": inc.priority},
    )
    db.commit()
    db.refresh(inc)
    DEFAULT_METRICS.incidents_created_total.labels(severity=inc.severity).inc()
    return inc


def list_incidents(
    db: Session,
    *,
    status: str | None = None,
    severity: str | None = None,
    source_pipeline: str | None = None,
    offset: int = 0,
    limit: int = 50,
) -> tuple[list[Incident], int]:
    stmt = select(Incident)
    count_stmt = select(func.count(Incident.id))
    if status:
        stmt = stmt.where(Incident.status == status)
        count_stmt = count_stmt.where(Incident.status == status)
    if severity:
        stmt = stmt.where(Incident.severity == severity)
        count_stmt = count_stmt.where(Incident.severity == severity)
    if source_pipeline:
        stmt = stmt.where(Incident.source_pipeline == source_pipeline)
        count_stmt = count_stmt.where(Incident.source_pipeline == source_pipeline)

    total = int(db.execute(count_stmt).scalar_one())
    items = list(
        db.execute(stmt.order_by(Incident.created_at.desc()).offset(offset).limit(limit)).scalars().all()
    )
    return items, total


def update_incident_metadata(db: Session, incident_id: str, payload: IncidentUpdate) -> Incident:
    inc = get_incident(db, incident_id)
    changed: dict[str, object] = {}
    if payload.title is not None:
        inc.title = payload.title
        changed["title"] = payload.title
    if payload.description is not None:
        inc.description = payload.description
        changed["description"] = "updated"
    if payload.severity is not None:
        inc.severity = payload.severity.value
        changed["severity"] = payload.severity.value
    if payload.priority is not None:
        inc.priority = payload.priority
        changed["priority"] = payload.priority

    if changed:
        inc.updated_at = _utc_now()
        _record_event(
            db,
            incident_id=inc.id,
            event_type="METADATA_UPDATED",
            actor=payload.actor,
            metadata=changed,
        )
        db.commit()
        db.refresh(inc)
    return inc


def transition_incident(
    db: Session,
    incident_id: str,
    payload: IncidentTransitionRequest,
) -> Incident:
    inc = get_incident(db, incident_id)
    current = IncidentStatus(inc.status)
    target = payload.target_status
    allowed = ALLOWED_INCIDENT_TRANSITIONS.get(current, frozenset())
    if target not in allowed:
        raise InvalidTransitionError(
            f"Invalid lifecycle transition: {current.value} -> {target.value}. "
            f"Allowed: {sorted(s.value for s in allowed)}."
        )

    now = _utc_now()
    prev = inc.status
    inc.status = target.value
    inc.updated_at = now
    if target == IncidentStatus.RESOLVED:
        inc.resolved_at = now
    elif target == IncidentStatus.CLOSED:
        inc.closed_at = now
    elif target == IncidentStatus.OPEN:
        inc.resolved_at = None
        inc.closed_at = None

    _record_event(
        db,
        incident_id=inc.id,
        event_type="STATUS_TRANSITION",
        actor=payload.actor,
        previous_status=prev,
        new_status=target.value,
        metadata={"reason": payload.reason},
    )
    db.commit()
    db.refresh(inc)
    DEFAULT_METRICS.incident_transitions_total.labels(target_status=target.value).inc()
    return inc


def attach_evidence(db: Session, incident_id: str, payload: EvidenceCreate) -> IncidentEvidence:
    inc = get_incident(db, incident_id)
    ev = IncidentEvidence(
        incident_id=inc.id,
        evidence_key=payload.evidence_key,
        evidence_source=payload.evidence_source,
        evidence_type=payload.evidence_type,
        reference_id=payload.reference_id,
        relation_name=payload.relation_name,
        column_name=payload.column_name,
        payload=payload.payload,
        provenance=payload.provenance,
    )
    db.add(ev)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError(
            f"Duplicate evidence_key '{payload.evidence_key}' for incident '{incident_id}'."
        ) from exc

    _record_event(
        db,
        incident_id=inc.id,
        event_type="EVIDENCE_ATTACHED",
        actor=payload.actor,
        metadata={"evidence_key": payload.evidence_key, "source": payload.evidence_source},
    )
    db.commit()
    db.refresh(ev)
    return ev


def run_and_persist_analysis(
    db: Session,
    incident_id: str,
    *,
    actor: str,
    dbt_project_dir: str | None = None,
) -> IncidentAnalysis:
    inc = get_incident(db, incident_id)
    evidence_items = list(
        db.execute(
            select(IncidentEvidence).where(IncidentEvidence.incident_id == inc.id)
        ).scalars().all()
    )

    report = run_deterministic_rca(
        incident_id=inc.id,
        evidence_items=evidence_items,
        dbt_project_dir=dbt_project_dir,
    )
    max_ver = db.execute(
        select(func.coalesce(func.max(IncidentAnalysis.version), 0)).where(
            IncidentAnalysis.incident_id == inc.id
        )
    ).scalar_one()
    next_version = int(max_ver) + 1

    analysis = IncidentAnalysis(
        incident_id=inc.id,
        version=next_version,
        engine_version="1.0.0",
        analysis_status=report.analysis_status,
        leading_candidate_id=(
            report.leading_candidate.candidate_id if report.leading_candidate else None
        ),
        source_vs_transformation=report.source_vs_transformation.value,
        confidence_category=report.overall_confidence.value,
        report_json=report.to_dict(),
        evidence_ids=[f.evidence_id for f in report.observed_facts],
    )
    db.add(analysis)
    _record_event(
        db,
        incident_id=inc.id,
        event_type="ANALYSIS_COMPLETED",
        actor=actor,
        metadata={
            "version": next_version,
            "analysis_status": report.analysis_status,
            "confidence": report.overall_confidence.value,
        },
    )
    db.commit()
    db.refresh(analysis)
    DEFAULT_METRICS.rca_executions_total.labels(status=report.analysis_status).inc()
    return analysis

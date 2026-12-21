"""FastAPI REST endpoints for DriftMedic Incident Management (Official Phase 15)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from analytics.lineage.blast_radius import calculate_blast_radius
from analytics.lineage.graph import build_project_lineage
from analytics.observability.metrics import DEFAULT_METRICS

from backend.app.core.config import get_settings
from backend.app.core.database import SessionLocal, get_db
from backend.app.models.incident import (
    Incident,
    IncidentAnalysis,
    IncidentEvidence,
    IncidentEvent,
    IncidentInvestigation,
)
from backend.app.schemas.incident import (
    AnalysisResponse,
    AnalyzeRequest,
    EventResponse,
    EvidenceCreate,
    EvidenceResponse,
    IncidentCreate,
    IncidentListResponse,
    IncidentResponse,
    IncidentTransitionRequest,
    IncidentUpdate,
    InvestigateRequest,
    InvestigationResponse,
)
from backend.app.services import incident_service as svc
from backend.app.services import investigation_service as inv_svc

router = APIRouter()
health_router = APIRouter(tags=["health"])


@health_router.get("/health/live")
def health_live() -> dict[str, str]:
    return {"status": "alive"}


@health_router.get("/metrics", include_in_schema=True)
def prometheus_metrics() -> Response:
    return Response(
        content=DEFAULT_METRICS.render_prometheus(),
        media_type="text/plain; version=0.0.4; charset=utf-8",
    )


@health_router.get("/health/ready")
def health_ready(db: Session = Depends(get_db)) -> dict[str, str]:
    try:
        db.execute(text("SELECT 1"))
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database connectivity check failed.",
        ) from None
    return {"status": "ready"}


@router.post("/incidents", response_model=IncidentResponse, status_code=status.HTTP_201_CREATED, tags=["incidents"])
def create_incident(payload: IncidentCreate, db: Session = Depends(get_db)):
    try:
        return svc.create_incident(db, payload)
    except svc.ConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from None


@router.get("/incidents", response_model=IncidentListResponse, tags=["incidents"])
def list_incidents(
    status_filter: str | None = Query(default=None, alias="status"),
    severity: str | None = Query(default=None),
    source_pipeline: str | None = Query(default=None),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
):
    items, total = svc.list_incidents(
        db,
        status=status_filter,
        severity=severity,
        source_pipeline=source_pipeline,
        offset=offset,
        limit=limit,
    )
    return IncidentListResponse(items=items, total=total, offset=offset, limit=limit)


@router.get("/incidents/{incident_id}", response_model=IncidentResponse, tags=["incidents"])
def get_incident(incident_id: str, db: Session = Depends(get_db)):
    try:
        return svc.get_incident(db, incident_id)
    except svc.NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from None


@router.patch("/incidents/{incident_id}", response_model=IncidentResponse, tags=["incidents"])
def update_incident(incident_id: str, payload: IncidentUpdate, db: Session = Depends(get_db)):
    try:
        return svc.update_incident_metadata(db, incident_id, payload)
    except svc.NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from None


@router.post("/incidents/{incident_id}/transitions", response_model=IncidentResponse, tags=["incidents"])
def transition_incident(
    incident_id: str, payload: IncidentTransitionRequest, db: Session = Depends(get_db)
):
    try:
        return svc.transition_incident(db, incident_id, payload)
    except svc.NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from None
    except svc.InvalidTransitionError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from None


@router.post(
    "/incidents/{incident_id}/evidence",
    response_model=EvidenceResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["evidence"],
)
def attach_evidence(incident_id: str, payload: EvidenceCreate, db: Session = Depends(get_db)):
    try:
        return svc.attach_evidence(db, incident_id, payload)
    except svc.NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from None
    except svc.ConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from None


@router.get("/incidents/{incident_id}/evidence", response_model=list[EvidenceResponse], tags=["evidence"])
def list_evidence(incident_id: str, db: Session = Depends(get_db)):
    try:
        svc.get_incident(db, incident_id)
    except svc.NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from None
    return list(
        db.execute(
            select(IncidentEvidence)
            .where(IncidentEvidence.incident_id == incident_id)
            .order_by(IncidentEvidence.recorded_at.asc())
        ).scalars().all()
    )


@router.post(
    "/incidents/{incident_id}/analyze",
    response_model=AnalysisResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["rca"],
)
def analyze_incident(
    incident_id: str, payload: AnalyzeRequest, db: Session = Depends(get_db)
):
    settings = get_settings()
    try:
        return svc.run_and_persist_analysis(
            db,
            incident_id,
            actor=payload.actor,
            dbt_project_dir=settings.dbt_project_dir if payload.include_dbt_lineage else None,
        )
    except svc.NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from None


@router.get("/incidents/{incident_id}/analyses", response_model=list[AnalysisResponse], tags=["rca"])
def list_analyses(incident_id: str, db: Session = Depends(get_db)):
    try:
        svc.get_incident(db, incident_id)
    except svc.NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from None
    return list(
        db.execute(
            select(IncidentAnalysis)
            .where(IncidentAnalysis.incident_id == incident_id)
            .order_by(IncidentAnalysis.version.asc())
        ).scalars().all()
    )


@router.get(
    "/incidents/{incident_id}/analyses/{analysis_id}",
    response_model=AnalysisResponse,
    tags=["rca"],
)
def get_analysis(incident_id: str, analysis_id: str, db: Session = Depends(get_db)):
    row = db.execute(
        select(IncidentAnalysis).where(
            IncidentAnalysis.incident_id == incident_id,
            IncidentAnalysis.id == analysis_id,
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Analysis not found.")
    return row


@router.get("/incidents/{incident_id}/events", response_model=list[EventResponse], tags=["events"])
def list_events(incident_id: str, db: Session = Depends(get_db)):
    try:
        svc.get_incident(db, incident_id)
    except svc.NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from None
    return list(
        db.execute(
            select(IncidentEvent)
            .where(IncidentEvent.incident_id == incident_id)
            .order_by(IncidentEvent.id.asc())
        ).scalars().all()
    )


@router.post(
    "/incidents/{incident_id}/investigate",
    response_model=InvestigationResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["investigation"],
)
def investigate_incident(
    incident_id: str, payload: InvestigateRequest, db: Session = Depends(get_db)
):
    try:
        return inv_svc.run_and_persist_investigation(
            db,
            incident_id,
            db_session_factory=SessionLocal,
            include_dbt_lineage=payload.include_dbt_lineage,
            actor=payload.actor,
            thread_id=payload.thread_id,
        )
    except svc.NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from None


@router.get(
    "/incidents/{incident_id}/investigations",
    response_model=list[InvestigationResponse],
    tags=["investigation"],
)
def list_investigations(incident_id: str, db: Session = Depends(get_db)):
    try:
        return inv_svc.list_investigations(db, incident_id)
    except svc.NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from None


@router.get(
    "/incidents/{incident_id}/investigations/{investigation_id}",
    response_model=InvestigationResponse,
    tags=["investigation"],
)
def get_investigation(
    incident_id: str, investigation_id: str, db: Session = Depends(get_db)
):
    try:
        return inv_svc.get_investigation(db, incident_id, investigation_id)
    except svc.NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from None


@router.get("/dashboard/summary", tags=["dashboard"])
def dashboard_summary(db: Session = Depends(get_db)) -> dict:
    from sqlalchemy import func

    total_incidents = int(db.execute(select(func.count(Incident.id))).scalar_one())
    status_rows = db.execute(
        select(Incident.status, func.count(Incident.id)).group_by(Incident.status)
    ).all()
    severity_rows = db.execute(
        select(Incident.severity, func.count(Incident.id)).group_by(Incident.severity)
    ).all()
    total_analyses = int(db.execute(select(func.count(IncidentAnalysis.id))).scalar_one())
    total_investigations = int(
        db.execute(select(func.count(IncidentInvestigation.id))).scalar_one()
    )
    active_investigations = int(
        db.execute(
            select(func.count(IncidentInvestigation.id)).where(
                IncidentInvestigation.status.in_(["PENDING", "RUNNING", "INTERRUPTED"])
            )
        ).scalar_one()
    )
    return {
        "total_incidents": total_incidents,
        "by_status": {str(s): int(c) for s, c in status_rows},
        "by_severity": {str(s): int(c) for s, c in severity_rows},
        "total_analyses": total_analyses,
        "total_investigations": total_investigations,
        "active_investigations": active_investigations,
    }


@router.get("/lineage/graph", tags=["lineage"])
def lineage_graph() -> dict:
    from pathlib import Path

    settings = get_settings()
    dbt_dir = Path(settings.dbt_project_dir)
    if not (dbt_dir / "dbt_project.yml").is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"dbt project not found at '{dbt_dir}'.",
        )
    graph = build_project_lineage(dbt_dir)
    nodes = [
        {
            "id": nid,
            "name": rel.name,
            "node_type": rel.node_kind.value if hasattr(rel, "node_kind") else str(getattr(rel, "resource_type", "model")),
            "schema": getattr(rel, "schema", "") or "",
            "column_count": sum(1 for c in graph.column_nodes.values() if c.relation_node_id == nid),
        }
        for nid, rel in sorted(graph.model_nodes.items())
    ]
    edges = [
        {
            "id": f"{e.source_id}->{e.target_id}",
            "source": e.source_id,
            "target": e.target_id,
            "edge_type": e.relation_kind,
        }
        for e in graph.model_edges
    ]
    return {
        "nodes": nodes,
        "edges": edges,
        "column_node_count": len(graph.column_nodes),
        "column_edge_count": len(graph.column_edges),
    }


@router.get("/lineage/blast-radius", tags=["lineage"])
def lineage_blast_radius(
    relation: str = Query(..., min_length=1),
    column: str = Query(..., min_length=1),
) -> dict:
    from pathlib import Path

    settings = get_settings()
    dbt_dir = Path(settings.dbt_project_dir)
    if not (dbt_dir / "dbt_project.yml").is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"dbt project not found at '{dbt_dir}'.",
        )
    graph = build_project_lineage(dbt_dir)
    res = calculate_blast_radius(graph, relation=relation, column=column)
    return res.to_dict()

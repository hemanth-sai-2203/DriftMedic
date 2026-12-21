"""Offline tests for Official Phase 16: MCP, LangGraph, Gemini, and Checkpoints."""

from __future__ import annotations

import pytest
from langgraph.checkpoint.memory import MemorySaver
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from analytics.investigation.checkpoints import (
    CheckpointConfigError,
    create_postgres_checkpointer_context,
)
from analytics.investigation.config import InvestigationConfig
from analytics.investigation.gemini_client import DeterministicFakeAssistant
from analytics.investigation.mcp_server import create_mcp_server
from analytics.investigation.models import InvestigationStatus
from analytics.investigation.tool_registry import (
    INVESTIGATION_TOOL_ALLOWLIST,
    InvestigationToolkit,
)
from analytics.investigation.workflow import run_investigation
from backend.app.core.database import Base
from backend.app.schemas.incident import EvidenceCreate, IncidentCreate
from backend.app.services import incident_service as svc


def _make_sqlite_session_factory():
    engine = create_engine(
        "sqlite:///:memory:",
        future=True,
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def _seed_incident_with_evidence(session_factory):
    with session_factory() as db:
        inc = svc.create_incident(
            db,
            IncidentCreate(
                title="Price unit scaling anomaly",
                description="Detected sudden spike in price values",
                source_pipeline="online_retail_ii",
                actor="pytest",
            ),
        )
        svc.attach_evidence(
            db,
            inc.id,
            EvidenceCreate(
                evidence_key="dq-price-001",
                evidence_source="phase11_dq",
                evidence_type="dq_rule_result",
                reference_id="RULE_PRICE_POSITIVE",
                relation_name="stg_online_retail_ii",
                column_name="price",
                payload={
                    "rule_id": "RULE_PRICE_POSITIVE",
                    "metric_group": "G4_PRICE_VALIDITY",
                    "status": "FAIL",
                    "observed_value": 12,
                    "expected_value": 0,
                    "message": "Found 12 non-positive prices.",
                },
                actor="pytest",
            ),
        )
        return inc.id


def test_mcp_server_initializes_and_registers_allowlisted_tools():
    factory = _make_sqlite_session_factory()
    server = create_mcp_server(db_session_factory=factory)
    assert server is not None
    assert "get_incident" in INVESTIGATION_TOOL_ALLOWLIST
    assert "run_deterministic_rca" in INVESTIGATION_TOOL_ALLOWLIST
    assert "calculate_column_blast_radius" in INVESTIGATION_TOOL_ALLOWLIST


def test_tool_registry_blocks_disallowed_and_over_limit_calls():
    factory = _make_sqlite_session_factory()
    toolkit = InvestigationToolkit(factory)
    res, rec = toolkit.dispatch(
        "execute_arbitrary_sql",
        {"query": "DROP TABLE incidents"},
        existing_calls=[],
        max_tool_calls=5,
    )
    assert res is None
    assert rec.status == "BLOCKED"

    res2, rec2 = toolkit.dispatch(
        "get_incident",
        {"incident_id": "missing"},
        existing_calls=[{"tool_name": "a"}],
        max_tool_calls=1,
    )
    assert res2 is None
    assert rec2.status == "BLOCKED"
    assert "max_tool_calls" in (rec2.error_message or "")


def test_workflow_completes_with_real_phase13_and_phase14_engines():
    factory = _make_sqlite_session_factory()
    inc_id = _seed_incident_with_evidence(factory)
    toolkit = InvestigationToolkit(factory, dbt_project_dir="analytics/dbt")
    fake_llm = DeterministicFakeAssistant()

    result = run_investigation(
        incident_id=inc_id,
        toolkit=toolkit,
        assistant=fake_llm,
        include_dbt_lineage=True,
    )
    assert result.status in (InvestigationStatus.COMPLETED, InvestigationStatus.INCONCLUSIVE)
    assert result.analysis_id is not None
    assert result.checkpoint_backend == "memory"
    assert result.iteration_count >= 5
    tool_names = [tc.tool_name for tc in result.tool_calls]
    assert "get_incident" in tool_names
    assert "list_incident_evidence" in tool_names
    assert "build_dbt_lineage_summary" in tool_names
    assert "run_deterministic_rca" in tool_names


def test_workflow_handles_insufficient_evidence_as_inconclusive():
    factory = _make_sqlite_session_factory()
    with factory() as db:
        inc = svc.create_incident(
            db,
            IncidentCreate(title="Empty incident", source_pipeline="online_retail_ii", actor="pytest"),
        )
        inc_id = inc.id

    toolkit = InvestigationToolkit(factory)
    result = run_investigation(
        incident_id=inc_id,
        toolkit=toolkit,
        assistant=DeterministicFakeAssistant(),
        include_dbt_lineage=False,
    )
    assert result.status == InvestigationStatus.INCONCLUSIVE
    assert result.analysis_id is None
    assert result.unresolved_questions


def test_workflow_handles_gemini_failure_and_strips_invalid_citations():
    factory = _make_sqlite_session_factory()
    inc_id = _seed_incident_with_evidence(factory)
    toolkit = InvestigationToolkit(factory)

    # 1. Gemini failure falls back gracefully
    res_err = run_investigation(
        incident_id=inc_id,
        toolkit=toolkit,
        assistant=DeterministicFakeAssistant(raise_error=TimeoutError("Gemini timeout")),
        include_dbt_lineage=False,
    )
    assert res_err.status in (InvestigationStatus.COMPLETED, InvestigationStatus.INCONCLUSIVE)
    assert "Assistant error handled gracefully" in res_err.narrative

    # 2. Unsupported citation IDs are stripped and flagged
    res_cite = run_investigation(
        incident_id=inc_id,
        toolkit=toolkit,
        assistant=DeterministicFakeAssistant(
            summary="Summary referencing fake ID.",
            cited_evidence_ids=["FABRICATED_ID_999"],
        ),
        include_dbt_lineage=False,
    )
    assert "FABRICATED_ID_999" in res_cite.invalid_citations
    assert "FABRICATED_ID_999" not in res_cite.cited_evidence_ids


def test_workflow_enforces_max_iterations():
    factory = _make_sqlite_session_factory()
    inc_id = _seed_incident_with_evidence(factory)
    toolkit = InvestigationToolkit(factory)
    cfg = InvestigationConfig(max_iterations=2)

    result = run_investigation(
        incident_id=inc_id,
        toolkit=toolkit,
        assistant=DeterministicFakeAssistant(),
        config=cfg,
        include_dbt_lineage=False,
    )
    assert result.status == InvestigationStatus.FAILED
    assert "max_iterations" in (result.error_message or "")


def test_workflow_interrupt_and_resume_with_checkpoint():
    factory = _make_sqlite_session_factory()
    inc_id = _seed_incident_with_evidence(factory)
    toolkit = InvestigationToolkit(factory)
    saver = MemorySaver()

    interrupted = run_investigation(
        incident_id=inc_id,
        toolkit=toolkit,
        assistant=DeterministicFakeAssistant(),
        include_dbt_lineage=False,
        thread_id="thread-resume-1",
        checkpointer=saver,
        interrupt_before=["generate_narrative"],
    )
    assert interrupted.status == InvestigationStatus.INTERRUPTED
    assert interrupted.analysis_id is not None

    resumed = run_investigation(
        incident_id=inc_id,
        toolkit=toolkit,
        assistant=DeterministicFakeAssistant(),
        include_dbt_lineage=False,
        thread_id="thread-resume-1",
        checkpointer=saver,
        resume=True,
    )
    assert resumed.status in (InvestigationStatus.COMPLETED, InvestigationStatus.INCONCLUSIVE)
    assert resumed.thread_id == "thread-resume-1"
    assert resumed.narrative


def test_postgres_checkpointer_validates_url():
    with pytest.raises(CheckpointConfigError):
        create_postgres_checkpointer_context("")
    with pytest.raises(CheckpointConfigError):
        create_postgres_checkpointer_context("sqlite:///local.db")

"""Targeted regression tests for Master Engineering Completion fixes."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from analytics.branch_remediation.approval_gate import (
    ApprovalError,
    approve_proposal,
    ensure_pr_handoff_allowed,
)
from analytics.branch_remediation.github_handoff import create_draft_pr_handoff
from analytics.branch_remediation.models import (
    ApprovalRecord,
    PatchFileChange,
    ProposalStatus,
    RemediationProposal,
    VerificationRun,
    VerificationVerdict,
)
from analytics.branch_remediation.patch_validator import validate_candidate_patch
from analytics.execution.dbt_adapter import ALLOWED_DBT_SELECTORS
from analytics.execution.query_catalogue import QUERY_CATALOGUE
from analytics.investigation.gemini_client import DeterministicFakeAssistant
from analytics.investigation.mcp_server import create_mcp_server
from analytics.investigation.models import InvestigationStatus
from analytics.investigation.tool_registry import InvestigationToolkit
from analytics.investigation.workflow import run_investigation
from analytics.observability.langfuse_bridge import LangfuseBridge, LangfuseConfig
from analytics.observability.logging import redact_string
from backend.app.core.database import Base, get_db
from backend.app.main import create_app
from backend.app.schemas.incident import EvidenceCreate, IncidentCreate
from backend.app.services import incident_service as svc

REPO_ROOT = Path(__file__).resolve().parents[1]


def _make_sqlite_session_factory():
    engine = create_engine(
        "sqlite:///:memory:",
        future=True,
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def test_patch_validator_blocks_dml_ddl_empty_and_binds_original_content():
    for bad_sql in (
        "INSERT INTO stg_online_retail_ii VALUES (1)",
        "UPDATE stg_online_retail_ii SET price = 0",
        "CREATE TABLE evil (id INT)",
        "REVOKE ALL ON stg_online_retail_ii FROM public",
        "   -- comment only\n",
    ):
        res = validate_candidate_patch(
            [
                PatchFileChange(
                    relative_path="analytics/dbt/models/staging/stg_online_retail_ii.sql",
                    original_content="SELECT 1",
                    proposed_content=bad_sql,
                )
            ],
            expected_base_commit="abc123",
        )
        assert res.valid is False, f"Expected rejection for SQL: {bad_sql!r}"

    # WHERE FALSE masking detected
    mask = validate_candidate_patch(
        [
            PatchFileChange(
                relative_path="analytics/dbt/models/staging/stg_online_retail_ii.sql",
                original_content="SELECT price FROM {{ source('raw', 'online_retail_ii') }}",
                proposed_content="SELECT price FROM {{ source('raw', 'online_retail_ii') }} WHERE FALSE",
            )
        ],
        expected_base_commit="abc123",
        allow_masking_warnings=False,
    )
    assert mask.valid is False
    assert mask.masking_warnings

    # Changing original_content changes patch_hash
    v1 = validate_candidate_patch(
        [
            PatchFileChange(
                relative_path="analytics/dbt/models/staging/stg_online_retail_ii.sql",
                original_content="SELECT 1 AS price",
                proposed_content="SELECT 2 AS price",
            )
        ],
        expected_base_commit="abc123",
    )
    v2 = validate_candidate_patch(
        [
            PatchFileChange(
                relative_path="analytics/dbt/models/staging/stg_online_retail_ii.sql",
                original_content="SELECT 99 AS price",
                proposed_content="SELECT 2 AS price",
            )
        ],
        expected_base_commit="abc123",
    )
    assert v1.patch_hash != v2.patch_hash


def test_approval_gate_blocks_non_approvable_status_and_github_handoff_safe_errors():
    prop = RemediationProposal(
        proposal_id="p1",
        incident_id="i1",
        candidate_patch_id="c1",
        target_repository="hemanth-sai-2203/DriftMedic",
        base_commit="abc123",
        base_branch="main",
        target_files=["analytics/dbt/models/staging/stg_online_retail_ii.sql"],
        patch_description="fix price",
        unified_diff="diff",
        patch_hash="hash1",
        changed_file_hashes={"a": "b"},
        rca_hypothesis_id="rca1",
        evidence_ids=["ev1"],
        proposer_id="dev_a",
        status=ProposalStatus.VALIDATION_FAILED,
    )
    vrun = VerificationRun(
        run_id="r1",
        proposal_id="p1",
        disposable_branch_id="br-1",
        parent_branch_id="br-dev",
        base_commit="abc123",
        patch_hash="hash1",
        before_state={},
        after_state={},
        dq_comparison=None,
        verdict=VerificationVerdict.VERIFIED,
    )
    with pytest.raises(ApprovalError, match="Cannot approve proposal in status"):
        approve_proposal(
            proposal=prop,
            verification=vrun,
            approver_id="rev_b",
            decision="APPROVED",
        )

    # Approve properly then check unsafe source_branch and missing live transport
    prop.status = ProposalStatus.VALIDATED
    approval = approve_proposal(
        proposal=prop,
        verification=vrun,
        approver_id="rev_b",
        decision="APPROVED",
    )
    with pytest.raises(ApprovalError, match="dedicated branch"):
        create_draft_pr_handoff(
            proposal=prop,
            verification=vrun,
            approval=approval,
            source_branch="main",
        )

    handoff = create_draft_pr_handoff(
        proposal=prop,
        verification=vrun,
        approval=approval,
        source_branch="driftmedic/fix-p1",
        transport=None,
        live_enabled=True,
    )
    assert handoff.creation_status == "FAILED"
    assert "not configured" in (handoff.error_message or "")

    # Tampering verdict fails handoff guard
    bad_vrun = VerificationRun(
        **{**vrun.__dict__, "verdict": VerificationVerdict.FAILED}
    )
    with pytest.raises(ApprovalError, match="verification verdict"):
        ensure_pr_handoff_allowed(prop, approval, bad_vrun)


def test_langfuse_active_flag_false_when_disabled():
    class _DummyClient:
        def trace(self, **kwargs):
            return "t1"

        def log_generation(self, **kwargs):
            pass

    disabled = LangfuseBridge(LangfuseConfig(enabled=False), client=_DummyClient())
    assert disabled.active is False
    assert disabled.start_trace(name="inv", correlation_id="c1", metadata={}) is None

    enabled = LangfuseBridge(LangfuseConfig(enabled=True), client=_DummyClient())
    assert enabled.active is True


def test_redact_string_masks_provider_tokens_and_query_secrets():
    raw = (
        "gemini=AIzaSyDummyKey12345678901234567 "
        "gh=ghp_1234567890abcdefghij123456 "
        "neon=npg_AbCdEf123456789 "
        "lf=sk-lf-1234567890abcdef "
        "url=https://example.test/api?api_key=mysecret&ok=1"
    )
    clean = redact_string(raw)
    assert "AIzaSyDummyKey" not in clean
    assert "ghp_1234567890" not in clean
    assert "npg_AbCdEf" not in clean
    assert "sk-lf-123456" not in clean
    assert "mysecret" not in clean
    assert "ok=1" in clean


def test_dbt_selectors_and_query_catalogue_match_real_dbt_project():
    dbt_dir = REPO_ROOT / "analytics" / "dbt"
    known_stems = {p.stem for p in dbt_dir.rglob("*.sql")}
    missing = sorted(sel for sel in ALLOWED_DBT_SELECTORS if sel not in known_stems)
    assert missing == [], f"Allowlisted dbt selectors missing from repo: {missing}"

    # Verify M1 and M4 SQL reference actual model columns
    inv_sql = (dbt_dir / "models" / "intermediate" / "int_online_retail_ii__invoice_metrics.sql").read_text(encoding="utf-8")
    assert "invoice_merchandise_revenue" in inv_sql and "event_date" in inv_sql
    q1 = QUERY_CATALOGUE["ACT_M1_INVESTIGATE_REVENUE_CONCENTRATION"].sql
    assert "invoice_merchandise_revenue" in q1 and "event_date" in q1
    assert "invoice_date_day" not in q1

    mart_sql = (dbt_dir / "models" / "marts" / "fct_daily_retail_kpis.sql").read_text(encoding="utf-8")
    assert "net_merchandise_sales" in mart_sql
    q4 = QUERY_CATALOGUE["ACT_M4_REVIEW_WEEKDAY_KPI_VARIANCE"].sql
    assert "net_merchandise_sales" in q4
    assert "net_merchandise_revenue" not in q4


def test_mcp_registers_all_seven_tools_and_rca_failure_is_not_inconclusive():
    factory = _make_sqlite_session_factory()
    server = create_mcp_server(db_session_factory=factory)
    tools = asyncio.run(server.list_tools())
    tool_names = {t.name for t in tools}
    assert tool_names == {
        "get_incident",
        "list_incident_evidence",
        "list_incident_analyses",
        "get_analysis_report",
        "build_dbt_lineage_summary",
        "calculate_column_blast_radius",
        "run_deterministic_rca",
    }

    with factory() as db:
        inc = svc.create_incident(
            db, IncidentCreate(title="RCA failure test", source_pipeline="online_retail_ii")
        )
        svc.attach_evidence(
            db,
            inc.id,
            EvidenceCreate(
                evidence_key="dq-fail-1",
                evidence_source="phase11_dq",
                evidence_type="dq_rule_result",
                reference_id="DQ_G5_VALID_SALE_POSITIVE_PRICE",
                payload={
                    "rule_id": "DQ_G5_VALID_SALE_POSITIVE_PRICE",
                    "metric_group": "GROUP_5_INVALID_PRICE",
                    "status": "FAIL",
                    "explanation": "Negative price found.",
                },
            ),
        )
        inc_id = inc.id

    class _FailingRCAToolkit(InvestigationToolkit):
        def run_deterministic_rca(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
            raise RuntimeError("DB failed with postgresql://u:topsecret@h/db")

    res = run_investigation(
        incident_id=inc_id,
        toolkit=_FailingRCAToolkit(factory),
        assistant=DeterministicFakeAssistant(),
        include_dbt_lineage=False,
    )
    assert res.status == InvestigationStatus.FAILED
    assert "topsecret" not in (res.error_message or "")


def test_backend_lineage_node_types_correlation_header_and_demo_rca_contract(monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("PUBLIC_DEMO_MODE", "false")
    factory = _make_sqlite_session_factory()
    app = create_app()

    def _override_db():
        db = factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_db
    client = TestClient(app)

    r_lin = client.get("/api/v1/lineage/graph", headers={"X-Correlation-ID": "req-corr-01"})
    assert r_lin.status_code == 200
    assert r_lin.headers.get("X-Correlation-ID") == "req-corr-01"
    nodes = r_lin.json()["nodes"]
    assert any(n["node_type"] == "source" for n in nodes)
    assert any(n["layer"] == "marts" for n in nodes)

    r_sum = client.get("/api/v1/dashboard/summary")
    assert r_sum.status_code == 200
    assert r_sum.json()["public_demo_mode"] is False

    # Seed-shaped canonical payload produces SOURCE_LEVEL with Phase 13 blast radius
    inc_id = client.post(
        "/api/v1/incidents",
        json={"title": "Demo contract check", "source_pipeline": "online_retail_ii"},
    ).json()["id"]
    client.post(
        f"/api/v1/incidents/{inc_id}/evidence",
        json={
            "evidence_key": "ev-g5-1",
            "evidence_source": "phase11_dq",
            "evidence_type": "dq_rule_result",
            "reference_id": "DQ_G5_VALID_SALE_POSITIVE_PRICE",
            "relation_name": "raw.online_retail_ii",
            "column_name": "price",
            "payload": {
                "rule_id": "DQ_G5_VALID_SALE_POSITIVE_PRICE",
                "metric_group": "GROUP_5_INVALID_PRICE",
                "status": "FAIL",
                "observed_value": 12,
                "expected_value": 0,
                "message": "Fallback message mapped to explanation.",
            },
        },
    )
    a = client.post(f"/api/v1/incidents/{inc_id}/analyze", json={"include_dbt_lineage": True})
    assert a.status_code == 201
    data = a.json()
    assert data["source_vs_transformation"] == "SOURCE_LEVEL"
    assert "model:fct_daily_retail_kpis" in data["report_json"]["affected_models"]
    facts = data["report_json"]["observed_facts"]
    assert any("Fallback message" in f["explanation"] for f in facts)

    # Duplicate investigation thread_id returns 409 Conflict instead of 500
    r1 = client.post(f"/api/v1/incidents/{inc_id}/investigate", json={"thread_id": "dup-thread-1", "include_dbt_lineage": False})
    assert r1.status_code == 201
    r2 = client.post(f"/api/v1/incidents/{inc_id}/investigate", json={"thread_id": "dup-thread-1", "include_dbt_lineage": False})
    assert r2.status_code == 409

"""Offline API & SQLAlchemy tests for Official Phase 15 Backend (SQLite in-memory)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.app.core.database import Base, build_engine, get_db
from backend.app.main import create_app


@pytest.fixture()
def client():
    engine = build_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)

    app = create_app()

    def _override_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_db
    with TestClient(app) as tc:
        yield tc
    engine.dispose()


def test_health_endpoints(client: TestClient) -> None:
    assert client.get("/health/live").json() == {"status": "alive"}
    assert client.get("/health/ready").json() == {"status": "ready"}


def test_incident_crud_lifecycle_and_reopen(client: TestClient) -> None:
    resp = client.post(
        "/api/v1/incidents",
        json={
            "title": "Negative price spike in retail feed",
            "description": "Detected 12 negative price rows.",
            "source_pipeline": "online_retail_ii",
            "severity": "CRITICAL",
            "priority": 1,
            "external_id": "ext-001",
            "actor": "alice",
        },
    )
    assert resp.status_code == 201
    inc = resp.json()
    inc_id = inc["id"]
    assert inc["status"] == "OPEN"

    # Duplicate external_id rejected
    dup = client.post(
        "/api/v1/incidents",
        json={"title": "Dup", "source_pipeline": "online_retail_ii", "external_id": "ext-001"},
    )
    assert dup.status_code == 409

    # Filtering & pagination
    lst = client.get("/api/v1/incidents", params={"status": "OPEN", "severity": "CRITICAL", "limit": 10})
    assert lst.status_code == 200
    assert lst.json()["total"] == 1

    # Metadata update
    upd = client.patch(f"/api/v1/incidents/{inc_id}", json={"priority": 2, "actor": "bob"})
    assert upd.status_code == 200 and upd.json()["priority"] == 2

    # Invalid transition OPEN -> RESOLVED blocked
    bad_tr = client.post(
        f"/api/v1/incidents/{inc_id}/transitions",
        json={"target_status": "RESOLVED", "actor": "alice", "reason": "skip investigation"},
    )
    assert bad_tr.status_code == 409

    # Valid lifecycle: OPEN -> INVESTIGATING -> RESOLVED -> OPEN (reopen) -> CLOSED
    for target in ("INVESTIGATING", "RESOLVED", "OPEN", "CLOSED"):
        tr = client.post(
            f"/api/v1/incidents/{inc_id}/transitions",
            json={"target_status": target, "actor": "alice", "reason": f"move to {target}"},
        )
        assert tr.status_code == 200 and tr.json()["status"] == target

    # Unknown incident -> 404
    assert client.get("/api/v1/incidents/does-not-exist").status_code == 404

    events = client.get(f"/api/v1/incidents/{inc_id}/events")
    assert events.status_code == 200
    assert len(events.json()) == 6  # create + update + 4 transitions


def test_evidence_dedup_and_real_phase14_rca_versioning(client: TestClient) -> None:
    inc_id = client.post(
        "/api/v1/incidents",
        json={"title": "Price shift", "source_pipeline": "online_retail_ii", "severity": "HIGH"},
    ).json()["id"]

    # Attach Phase 11 DQ evidence
    ev11_body = {
        "evidence_key": "dq:G5:neg_price",
        "evidence_source": "phase11_dq",
        "evidence_type": "rule_result",
        "reference_id": "DQ_G5_NO_NEGATIVE_PRICE",
        "relation_name": "raw.online_retail_ii",
        "column_name": "price",
        "payload": {
            "rule_id": "DQ_G5_NO_NEGATIVE_PRICE",
            "metric_group": "GROUP_5_INVALID_PRICE",
            "rule_name": "No negative prices",
            "status": "FAIL",
            "observed_value": 12,
            "expected_value": 0,
            "severity": "CRITICAL",
            "explanation": "12 negative price rows.",
        },
        "provenance": {"phase": 11},
    }
    assert client.post(f"/api/v1/incidents/{inc_id}/evidence", json=ev11_body).status_code == 201
    # Duplicate evidence_key rejected
    assert client.post(f"/api/v1/incidents/{inc_id}/evidence", json=ev11_body).status_code == 409

    # Attach Phase 12 anomaly evidence
    ev12_body = {
        "evidence_key": "anom:m3:01",
        "evidence_source": "phase12_anomaly",
        "evidence_type": "anomaly_result",
        "reference_id": "anom_m3_01",
        "relation_name": "stg_online_retail_ii",
        "column_name": "price",
        "payload": {
            "anomaly_id": "anom_m3_01",
            "monitor_id": "M3_UNIT_PRICE_DISTRIBUTION",
            "metric_name": "unit_price_psi",
            "status": "ANOMALY",
            "severity": "HIGH",
            "observed_value": 0.85,
            "baseline_value": 0.04,
            "deviation": 0.81,
            "explanation": "PSI shifted.",
        },
        "provenance": {"phase": 12},
    }
    assert client.post(f"/api/v1/incidents/{inc_id}/evidence", json=ev12_body).status_code == 201

    # Invoke real Phase 14 DeterministicRCAEngine + Phase 13 SQLGlot lineage
    a1 = client.post(f"/api/v1/incidents/{inc_id}/analyze", json={"include_dbt_lineage": True, "actor": "alice"})
    assert a1.status_code == 201
    d1 = a1.json()
    assert d1["version"] == 1
    assert d1["analysis_status"] == "DIAGNOSED"
    assert d1["source_vs_transformation"] == "BOTH_OR_CASCADE"
    assert d1["confidence_category"] == "HIGH"
    assert "model:fct_daily_retail_kpis" in d1["report_json"]["affected_models"]

    # Re-analyze creates immutable version 2
    a2 = client.post(f"/api/v1/incidents/{inc_id}/analyze", json={"include_dbt_lineage": False, "actor": "alice"})
    assert a2.status_code == 201 and a2.json()["version"] == 2

    all_analyses = client.get(f"/api/v1/incidents/{inc_id}/analyses").json()
    assert len(all_analyses) == 2
    assert client.get(f"/api/v1/incidents/{inc_id}/analyses/{d1['id']}").status_code == 200

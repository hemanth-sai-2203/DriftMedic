"""Tests for Stage 1 Interactive Lab backend, synthetic fixture, security boundary, and patch validator."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from analytics.fault_injection.baseline import classify_record, load_classification_policy
from analytics.fault_injection.fixtures.synthetic_demo import (
    build_synthetic_demo_rows,
    synthetic_fixture_fingerprint,
)
from backend.app.core.config import ConfigurationError, Settings
from backend.app.core.demo_limits import (
    LAB_RATE_LIMITER,
    LAB_RUN_CACHE,
    BoundedDemoRunCache,
    is_allowed_lab_request,
)
from backend.app.main import create_app

REPO_ROOT = Path(__file__).resolve().parents[2]
ALLOWLISTED_MODEL = "analytics/dbt/models/staging/stg_online_retail_ii.sql"


@pytest.fixture(autouse=True)
def _reset_lab_state():
    LAB_RATE_LIMITER.reset()
    LAB_RUN_CACHE.clear()
    yield
    LAB_RATE_LIMITER.reset()
    LAB_RUN_CACHE.clear()


def _lab_client(monkeypatch: pytest.MonkeyPatch, *, demo: bool = True, lab: bool = True) -> TestClient:
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("PUBLIC_DEMO_MODE", "true" if demo else "false")
    monkeypatch.setenv("PUBLIC_INTERACTIVE_LAB_ENABLED", "true" if lab else "false")
    return TestClient(create_app())


def test_config_defaults_and_invalid_combination(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.delenv("PUBLIC_DEMO_MODE", raising=False)
    monkeypatch.delenv("PUBLIC_INTERACTIVE_LAB_ENABLED", raising=False)
    s = Settings()
    assert s.public_demo_mode is False
    assert s.public_interactive_lab_enabled is False

    # Enabling demo mode must NOT auto-enable the interactive lab.
    monkeypatch.setenv("PUBLIC_DEMO_MODE", "true")
    assert Settings().public_interactive_lab_enabled is False

    # Enabling interactive lab without public demo mode must fail safely.
    monkeypatch.setenv("PUBLIC_DEMO_MODE", "false")
    monkeypatch.setenv("PUBLIC_INTERACTIVE_LAB_ENABLED", "true")
    with pytest.raises(ConfigurationError, match="PUBLIC_DEMO_MODE=true"):
        Settings()


def test_exact_path_allowlist_and_bypass_rejection():
    assert is_allowed_lab_request("GET", "/api/v1/demo/scenarios") is True
    assert is_allowed_lab_request("POST", "/api/v1/demo/runs") is True
    assert is_allowed_lab_request("POST", "/api/v1/demo/validate-patch") is True
    assert is_allowed_lab_request("GET", "/api/v1/demo/runs/demo_0123456789abcdef") is True

    for method, bad_path in (
        ("POST", "/api/v1/demo/runs/"),
        ("POST", "/api/v1/demo/runs/extra"),
        ("POST", "/api/v1/demo%2fruns"),
        ("POST", "/api/v1/demo/extra"),
        ("DELETE", "/api/v1/demo/runs/demo_0123456789abcdef"),
        ("GET", "/api/v1/demo/runs/../scenarios"),
        ("GET", "/api/v1/demo/runs/not-a-valid-id"),
        ("POST", "/api/v1/incidents"),
    ):
        assert is_allowed_lab_request(method, bad_path) is False, f"{method} {bad_path} should be rejected"


def test_lab_disabled_blocks_all_demo_endpoints(monkeypatch: pytest.MonkeyPatch):
    client = _lab_client(monkeypatch, demo=True, lab=False)
    assert client.get("/api/v1/demo/scenarios").status_code == 403
    assert client.post("/api/v1/demo/runs", json={"scenario_id": "F08"}).status_code == 403
    assert (
        client.post(
            "/api/v1/demo/validate-patch",
            json={"relative_path": ALLOWLISTED_MODEL, "proposed_content": "SELECT 1"},
        ).status_code
        == 403
    )


def test_non_lab_mutations_remain_blocked_when_lab_enabled(monkeypatch: pytest.MonkeyPatch):
    client = _lab_client(monkeypatch, demo=True, lab=True)
    assert client.post("/api/v1/incidents", json={"title": "blocked"}).status_code == 403
    assert client.post("/api/v1/incidents/fake/analyze", json={}).status_code == 403
    assert client.post("/api/v1/incidents/fake/investigate", json={}).status_code == 403
    assert client.put("/api/v1/demo/runs", json={"scenario_id": "F08"}).status_code == 403
    assert client.delete("/api/v1/demo/runs/demo_0123456789abcdef").status_code == 403
    assert client.post("/api/v1/demo/runs/", json={"scenario_id": "F08"}).status_code == 403
    assert client.post("/api/v1/demo/extra", json={}).status_code == 403


def test_synthetic_fixture_integrity_and_determinism():
    rows_a = build_synthetic_demo_rows()
    rows_b = build_synthetic_demo_rows()
    assert len(rows_a) == 264
    assert synthetic_fixture_fingerprint(rows_a) == synthetic_fixture_fingerprint(rows_b)

    policy = load_classification_policy()
    counts = Counter(classify_record(r, policy)[0] for r in rows_a)
    assert counts["VALID_SALE"] == 240
    assert counts["CANCELLATION_RETURN"] == 12
    assert counts["INVENTORY_ADJUSTMENT"] == 8
    assert counts["NON_MERCHANDISE_FEE"] == 4


def test_list_scenarios_exposes_only_allowlist_and_no_ground_truth(monkeypatch: pytest.MonkeyPatch):
    client = _lab_client(monkeypatch, demo=True, lab=True)
    res = client.get("/api/v1/demo/scenarios")
    assert res.status_code == 200
    items = res.json()
    ids = [i["scenario_id"] for i in items]
    assert ids == ["F01", "F06", "F08", "F10", "F13", "C02"]
    for forbidden_key in (
        "ground_truth_label",
        "expected_root_cause",
        "expected_evidence",
        "expected_metrics",
        "expected_diagnosis",
    ):
        for item in items:
            assert forbidden_key not in item


@pytest.mark.parametrize(
    "scenario_id,expected_dq_status,expected_failed_rule,expected_rca_status",
    [
        ("F01", "FAIL", "DQ_G8_EXPECTED_BATCH_PRESENT", "DIAGNOSED"),
        ("F06", "FAIL", "DQ_G1_CUSTOMER_ID_COMPLETENESS_REGRESSION", "DIAGNOSED"),
        ("F08", "FAIL", "DQ_G5_UNIT_PRICE_SOURCE_MATCH", "DIAGNOSED"),
        ("F10", "FAIL", "DQ_G8_NO_JOIN_FANOUT", "DIAGNOSED"),
        ("F13", "FAIL", "DQ_G7_WRITEOFF_PRECEDENCE", "DIAGNOSED"),
        ("C02", "PASS", None, "CLEAN"),
    ],
)
def test_all_supported_scenarios_execute_real_engines(
    monkeypatch: pytest.MonkeyPatch,
    scenario_id: str,
    expected_dq_status: str,
    expected_failed_rule: str | None,
    expected_rca_status: str,
):
    client = _lab_client(monkeypatch, demo=True, lab=True)
    res = client.post("/api/v1/demo/runs", json={"scenario_id": scenario_id})
    assert res.status_code == 201, res.text
    body = res.json()

    assert body["scenario_id"] == scenario_id
    assert body["execution_status"] == "COMPLETED"
    assert body["data_provenance"]["source_kind"] == "synthetic_fixture"
    assert body["data_provenance"]["contains_real_customer_data"] is False
    assert body["data_provenance"]["production_detection"] is False
    assert body["dq_overall_status"] == expected_dq_status

    failed_ids = [r["rule_id"] for r in body["dq_rules"] if r["status"] == "FAIL"]
    if expected_failed_rule is None:
        assert failed_ids == []
        assert body["rca_status"] == "CLEAN"
        assert all(m["status"] in ("NORMAL", "INSUFFICIENT_DATA") for m in body["statistical_monitors"])
    else:
        assert expected_failed_rule in failed_ids
        assert body["rca_status"] == expected_rca_status
        assert len(body["rca_candidates"]) >= 1

    if scenario_id == "F06":
        m5 = next(m for m in body["statistical_monitors"] if m["monitor_id"] == "M5_CUSTOMER_ID_NULL_RATE")
        assert m5["status"] == "ANOMALY"
    if scenario_id == "F08":
        m3 = next(m for m in body["statistical_monitors"] if m["monitor_id"] == "M3_UNIT_PRICE_DISTRIBUTION")
        assert m3["status"] == "ANOMALY"
        assert body["affected_models"]
    if scenario_id == "F01":
        assert body["observed_metrics"]["kpis"] is None

    # Retrieval from bounded cache matches immediately returned payload.
    fetch = client.get(f"/api/v1/demo/runs/{body['run_id']}")
    assert fetch.status_code == 200
    assert fetch.json()["run_id"] == body["run_id"]
    assert fetch.json()["dq_overall_status"] == expected_dq_status


def test_determinism_invalid_scenario_and_cache_bounds(monkeypatch: pytest.MonkeyPatch):
    client = _lab_client(monkeypatch, demo=True, lab=True)

    r1 = client.post("/api/v1/demo/runs", json={"scenario_id": "F08"}).json()
    r2 = client.post("/api/v1/demo/runs", json={"scenario_id": "F08"}).json()
    assert r1["run_id"] != r2["run_id"]
    assert r1["baseline_metrics"] == r2["baseline_metrics"]
    assert r1["observed_metrics"] == r2["observed_metrics"]
    assert r1["dq_rules"] == r2["dq_rules"]
    assert len(r1["rca_candidates"]) == len(r2["rca_candidates"])
    for c1, c2 in zip(r1["rca_candidates"], r2["rca_candidates"]):
        assert {k: v for k, v in c1.items() if k != "supporting_evidence_ids"} == {
            k: v for k, v in c2.items() if k != "supporting_evidence_ids"
        }

    assert client.post("/api/v1/demo/runs", json={"scenario_id": "F02"}).status_code == 400
    assert client.post("/api/v1/demo/runs", json={"scenario_id": "BAD"}).status_code == 400
    assert client.get("/api/v1/demo/runs/demo_ffffffffffffffff").status_code == 404
    assert client.get("/api/v1/demo/runs/invalid").status_code == 400

    # Bounded LRU cache eviction check
    cache = BoundedDemoRunCache(max_entries=3, ttl_seconds=60.0)
    for i in range(5):
        cache.put(f"demo_{i:016x}", {"i": i})
    assert len(cache) == 3
    assert cache.get(f"demo_{0:016x}") is None
    assert cache.get(f"demo_{4:016x}") == {"i": 4}

    # Immediate TTL expiration check
    short = BoundedDemoRunCache(max_entries=2, ttl_seconds=0.0)
    short.put("demo_0000000000000001", {"x": 1})
    assert short.get("demo_0000000000000001") is None


def test_rate_limit_and_payload_size(monkeypatch: pytest.MonkeyPatch):
    from backend.app.core.demo_limits import ProcessLocalRateLimiter

    client = _lab_client(monkeypatch, demo=True, lab=True)
    # Oversized run request (> 4 KB)
    big_body = '{"scenario_id": "F08", "pad": "' + ("a" * 5000) + '"}'
    resp = client.post(
        "/api/v1/demo/runs",
        content=big_body,
        headers={"Content-Type": "application/json"},
    )
    assert resp.status_code in (413, 422)

    # Deterministic sliding-window rate limiter check with injectable clock
    now = [1000.0]
    limiter = ProcessLocalRateLimiter(
        max_requests=20,
        window_seconds=60.0,
        clock=lambda: now[0],
    )
    assert all(limiter.allow("127.0.0.1") for _ in range(20))
    assert limiter.allow("127.0.0.1") is False
    # Different client is unaffected
    assert limiter.allow("10.0.0.2") is True
    # Advancing past the window allows requests again
    now[0] += 60.01
    assert limiter.allow("127.0.0.1") is True

    # Confirm HTTP endpoint enforces 429 when limiter blocks
    monkeypatch.setattr("backend.app.api.demo_routes.LAB_RATE_LIMITER", limiter)
    now[0] = 2000.0
    for _ in range(20):
        assert limiter.allow("testclient") is True
    assert client.post("/api/v1/demo/runs", json={"scenario_id": "C02"}).status_code == 429


def test_stateless_patch_validation_safety_and_no_file_writes(monkeypatch: pytest.MonkeyPatch):
    client = _lab_client(monkeypatch, demo=True, lab=True)
    model_file = REPO_ROOT / ALLOWLISTED_MODEL
    original_bytes = model_file.read_bytes()

    # Valid patch
    ok = client.post(
        "/api/v1/demo/validate-patch",
        json={
            "relative_path": ALLOWLISTED_MODEL,
            "proposed_content": "SELECT price, quantity FROM {{ source('raw', 'online_retail_ii') }} WHERE price > 0",
        },
    )
    assert ok.status_code == 200
    body = ok.json()
    assert body["valid"] is True
    assert body["sql_executed"] is False
    assert body["filesystem_modified"] is False
    assert body["patch_hash"]

    # Unsafe SQL payloads
    for bad_sql in (
        "DROP TABLE stg_online_retail_ii",
        "DELETE FROM stg_online_retail_ii",
        "UPDATE stg_online_retail_ii SET price = 0",
        "INSERT INTO stg_online_retail_ii VALUES (1)",
        "ALTER TABLE stg_online_retail_ii ADD COLUMN x INT",
        "SELECT 1 FROM {{ source('raw', 'online_retail_ii') }} WHERE FALSE",
        "   -- comment only\n",
    ):
        res = client.post(
            "/api/v1/demo/validate-patch",
            json={"relative_path": ALLOWLISTED_MODEL, "proposed_content": bad_sql},
        )
        assert res.status_code == 200
        assert res.json()["valid"] is False, f"Expected rejection for {bad_sql!r}"

    # Path traversal & unallowlisted paths
    for bad_path in (
        "../backend/app/main.py",
        "analytics/dbt/models/../../config/fault_scenarios.yaml",
        "README.md",
        "/etc/passwd.sql",
    ):
        res = client.post(
            "/api/v1/demo/validate-patch",
            json={"relative_path": bad_path, "proposed_content": "SELECT 1"},
        )
        assert res.status_code == 200
        assert res.json()["valid"] is False

    # Oversized SQL (> 32 KB)
    big_sql = "SELECT 1 AS a -- " + ("x" * 34000)
    res = client.post(
        "/api/v1/demo/validate-patch",
        json={"relative_path": ALLOWLISTED_MODEL, "proposed_content": big_sql},
    )
    assert res.status_code in (413, 422)

    # Confirm zero modification to repository file
    assert model_file.read_bytes() == original_bytes

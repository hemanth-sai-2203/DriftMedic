"""Focused tests for Official Phase 14 Deterministic Root-Cause Analysis."""

from __future__ import annotations

import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from analytics.lineage.graph import build_project_lineage
from analytics.root_cause.cli import main as rca_cli
from analytics.root_cause.evidence_normalizer import (
    normalize_phase11_findings,
    normalize_phase12_findings,
)
from analytics.root_cause.ranking import ConfidenceCategory, FaultOrigin
from analytics.root_cause.rca_engine import DeterministicRCAEngine

DBT_DIR = REPO_ROOT / "analytics" / "dbt"


def _dq_fail_price() -> dict:
    return {
        "rule_results": [
            {
                "rule_id": "DQ_G5_NO_NEGATIVE_PRICE",
                "metric_group": "GROUP_5_INVALID_PRICE",
                "rule_name": "No negative prices",
                "status": "FAIL",
                "observed_value": 12,
                "expected_value": 0,
                "severity": "CRITICAL",
                "explanation": "12 negative price rows detected.",
            },
            {
                "rule_id": "DQ_G4_NO_ZERO_QTY",
                "metric_group": "GROUP_4_INVALID_QUANTITY",
                "rule_name": "No zero qty",
                "status": "PASS",
                "observed_value": 0,
                "expected_value": 0,
                "severity": "HIGH",
                "explanation": "Zero quantity check passed.",
            },
        ]
    }


def _anom_price() -> dict:
    return {
        "anomalies": [
            {
                "anomaly_id": "anom_m3_01",
                "monitor_id": "M3_UNIT_PRICE_DISTRIBUTION",
                "metric_name": "unit_price_psi",
                "status": "ANOMALY",
                "severity": "HIGH",
                "observed_value": 0.85,
                "baseline_value": 0.04,
                "deviation": 0.81,
                "explanation": "Unit price PSI shifted significantly.",
                "limitations": "Statistical shift alone does not prove root cause.",
            }
        ],
        "monitor_results": [],
    }


def test_source_fault_fusion_with_real_phase13_lineage() -> None:
    graph = build_project_lineage(DBT_DIR)
    engine = DeterministicRCAEngine()

    r1 = engine.analyze(
        incident_id="inc_price_01",
        dq_report=_dq_fail_price(),
        anomaly_report=_anom_price(),
        lineage_graph=graph,
    )
    r2 = engine.analyze(
        incident_id="inc_price_01",
        dq_report=_dq_fail_price(),
        anomaly_report=_anom_price(),
        lineage_graph=graph,
    )

    assert r1.to_dict() == r2.to_dict()  # Exact determinism
    assert r1.analysis_status == "DIAGNOSED"
    assert r1.leading_candidate is not None
    assert r1.leading_candidate.column == "price"
    assert r1.leading_candidate.fault_origin == FaultOrigin.BOTH_OR_CASCADE
    assert r1.leading_candidate.confidence == ConfidenceCategory.HIGH
    assert r1.leading_candidate.score == 100  # 40 DQ + 25 anom + 20 lineage + 15 bonus
    assert "model:fct_daily_retail_kpis" in r1.affected_models
    assert "col:model:fct_daily_retail_kpis.gross_merchandise_sales" in r1.affected_columns
    # Anti-leakage: no scenario IDs or ground-truth fields in facts/hypotheses
    assert all("scenario" not in f.source_id.lower() for f in r1.observed_facts)


def test_downstream_only_anomaly_and_clean_control() -> None:
    engine = DeterministicRCAEngine()
    anom_only = {
        "anomalies": [
            {
                "anomaly_id": "anom_m4_01",
                "monitor_id": "M4_WEEKDAY_ROBUST_KPI",
                "metric_name": "gross_merchandise_sales",
                "status": "ANOMALY",
                "severity": "MEDIUM",
                "observed_value": 1000.0,
                "baseline_value": 50000.0,
                "deviation": -49000.0,
                "explanation": "Weekday robust z-score deviation.",
            }
        ],
        "monitor_results": [],
    }
    rep = engine.analyze(incident_id="inc_m4", dq_report={"rule_results": []}, anomaly_report=anom_only)
    assert rep.analysis_status == "DIAGNOSED"
    assert rep.source_vs_transformation == FaultOrigin.TRANSFORMATION_LEVEL
    assert rep.leading_candidate is not None
    assert rep.leading_candidate.confidence == ConfidenceCategory.LOW
    assert any("NOT proof" in lim for lim in rep.leading_candidate.limitations)

    clean = engine.analyze(incident_id="inc_clean", dq_report={"rule_results": []}, anomaly_report={"anomalies": []})
    assert clean.analysis_status == "CLEAN"
    assert clean.leading_candidate is None
    assert clean.overall_confidence == ConfidenceCategory.INCONCLUSIVE


def test_contradiction_penalty_and_normalization() -> None:
    ev11 = normalize_phase11_findings(
        {
            "rule_results": [
                {"rule_id": "R_FAIL", "metric_group": "GROUP_5_INVALID_PRICE", "status": "FAIL", "severity": "HIGH", "explanation": "fail"},
                {"rule_id": "R_PASS", "metric_group": "GROUP_5_INVALID_PRICE", "status": "PASS", "severity": "LOW", "explanation": "pass"},
            ]
        }
    )
    assert len(ev11) == 2
    assert normalize_phase12_findings(None) == []

    rep = DeterministicRCAEngine().analyze(
        incident_id="inc_contra",
        dq_report={
            "rule_results": [
                {"rule_id": "R_FAIL", "metric_group": "GROUP_5_INVALID_PRICE", "status": "FAIL", "severity": "HIGH", "explanation": "fail"},
                {"rule_id": "R_PASS", "metric_group": "GROUP_5_INVALID_PRICE", "status": "PASS", "severity": "LOW", "explanation": "pass"},
            ]
        },
    )
    assert rep.leading_candidate is not None
    assert rep.leading_candidate.score_components["contradiction_penalty"] == -15
    assert rep.leading_candidate.contradicting_evidence_ids


def test_root_cause_cli_diagnose(tmp_path: Path, capsys) -> None:
    dq_p = tmp_path / "dq.json"
    an_p = tmp_path / "an.json"
    out_j = tmp_path / "rca.json"
    out_m = tmp_path / "rca.md"
    dq_p.write_text(json.dumps(_dq_fail_price()), encoding="utf-8")
    an_p.write_text(json.dumps(_anom_price()), encoding="utf-8")

    rc = rca_cli(
        [
            "diagnose",
            "--incident-id", "inc_cli_1",
            "--dq-report", str(dq_p),
            "--anomaly-report", str(an_p),
            "--dbt-dir", str(DBT_DIR),
            "--json-out", str(out_j),
            "--md-out", str(out_m),
        ]
    )
    assert rc == 0
    assert out_j.is_file() and out_m.is_file()
    payload = json.loads(capsys.readouterr().out)
    assert payload["incident_id"] == "inc_cli_1"
    assert payload["analysis_status"] == "DIAGNOSED"

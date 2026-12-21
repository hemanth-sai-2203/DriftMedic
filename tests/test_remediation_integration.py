"""End-to-end integration tests for Phase 14 CLI, determinism, and Phase 13 chaining."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from analytics.remediation.cli import main as cli_main
from analytics.remediation.recommender import RemediationRecommender
from analytics.remediation.reports import RemediationReportManager
from analytics.root_cause.analyzer import RootCauseAnalyzer

EXPECTED_BASELINE_SHA256 = "e5892c00fed3c3e22c274aa05cbc35096e368e2ce28cef984815fe5dde96ced1"


def _synthetic_phase12_report(*, include_anomaly: bool) -> dict:
    anomalies = []
    if include_anomaly:
        anomalies.append(
            {
                "anomaly_id": "anom_f08_price",
                "monitor_id": "M3_UNIT_PRICE_DISTRIBUTION",
                "metric_name": "unit_price_psi",
                "status": "ANOMALY",
                "severity": "CRITICAL",
                "observed_value": 1.24,
                "baseline_value": 0.04,
                "score": 1.24,
                "threshold": 0.25,
                "evaluation_period": "2011-10-12",
                "baseline_period": "2009-12-01..2011-06-30",
                "evidence": {"psi": 1.24, "slice_rows": 1400},
            }
        )
    return {
        "evaluation_id": "eval_f08_test" if include_anomaly else "eval_c01_test",
        "dataset_fingerprint": EXPECTED_BASELINE_SHA256,
        "calibration_fingerprint": "cal_phase12_test",
        "engine_version": "1.0.0",
        "started_at_utc": "2026-01-01T00:00:00+00:00",
        "completed_at_utc": "2026-01-01T00:00:01+00:00",
        "overall_status": "ANOMALIES_DETECTED" if include_anomaly else "CLEAN",
        "anomaly_count": len(anomalies),
        "anomalies": anomalies,
        "insufficient_data_notes": [],
        "provenance": {"source": "synthetic_test"},
    }


def test_phase13_to_phase14_chain_and_cli_workflow(tmp_path: Path, capsys) -> None:
    analyzer = RootCauseAnalyzer(output_root=tmp_path / "rca")
    p12_fault = _synthetic_phase12_report(include_anomaly=True)
    p13_fault_report, inv_path, _ = analyzer.analyze_dict(p12_fault, investigation_id="rca_f08_test")
    assert p13_fault_report.explanation_count == 1

    out_dir = tmp_path / "plans"
    rc = cli_main(["--output-root", str(out_dir), "recommend", str(inv_path)])
    assert rc == 0
    rec_summary = json.loads(capsys.readouterr().out)
    plan_id = rec_summary["plan_id"]
    assert rec_summary["recommendation_count"] == 1
    assert rec_summary["execution_enabled"] is False
    assert Path(rec_summary["json_path"]).is_file()
    assert Path(rec_summary["md_path"]).is_file()

    # list / show / validate
    assert cli_main(["--output-root", str(out_dir), "list"]) == 0
    listed = json.loads(capsys.readouterr().out)
    assert len(listed) == 1 and listed[0]["plan_id"] == plan_id

    assert cli_main(["--output-root", str(out_dir), "show", plan_id]) == 0
    shown = json.loads(capsys.readouterr().out)
    rec_id = shown["recommendations"][0]["recommendation_id"]

    assert cli_main(["--output-root", str(out_dir), "validate", plan_id]) == 0
    assert json.loads(capsys.readouterr().out)["valid"] is True

    # transition -> approve -> dry-run
    assert (
        cli_main(
            [
                "--output-root",
                str(out_dir),
                "transition",
                plan_id,
                rec_id,
                "PENDING_APPROVAL",
                "--actor",
                "engineer_1",
                "--reason",
                "Submit for human approval.",
            ]
        )
        == 0
    )
    capsys.readouterr()

    assert (
        cli_main(
            [
                "--output-root",
                str(out_dir),
                "approve",
                plan_id,
                rec_id,
                "--approver-id",
                "lead_1",
                "--role",
                "senior_data_engineer",
                "--reason",
                "Approved for offline dry-run check.",
            ]
        )
        == 0
    )
    capsys.readouterr()

    assert (
        cli_main(["--output-root", str(out_dir), "dry-run", plan_id, rec_id]) == 0
    )
    dr_out = json.loads(capsys.readouterr().out)
    assert dr_out["status"] == "DRY_RUN_COMPLETED"
    assert dr_out["data_modified"] is False
    assert dr_out["execution_enabled"] is False


def test_clean_control_produces_zero_recommendations_and_determinism(tmp_path: Path) -> None:
    analyzer = RootCauseAnalyzer(output_root=tmp_path / "rca")
    p12_clean = _synthetic_phase12_report(include_anomaly=False)
    p13_clean_report, _, _ = analyzer.analyze_dict(p12_clean, investigation_id="rca_c01_test")
    p13_clean = p13_clean_report.to_dict()

    recommender = RemediationRecommender()
    plan_a = recommender.recommend_from_investigation(p13_clean)
    plan_b = recommender.recommend_from_investigation(p13_clean)
    assert plan_a.recommendation_count == 0
    assert plan_b.recommendation_count == 0

    cmp = RemediationReportManager.compare_reports(plan_a.to_dict(), plan_b.to_dict())
    assert cmp["equivalent"] is True


def test_phase3_manifest_fingerprint_unchanged() -> None:
    manifest_path = REPO_ROOT / "data" / "processed" / "raw" / "online_retail_ii" / "manifest.json"
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        # Verify raw workbook SHA-256 remains immutable
        assert manifest["source"]["sha256"] == (
            "bcbe73b35f5b7babf197fb0cb983a11f5d9ff929078d4aa53d171b1f2df2e980"
        )
        sheets = {s["sheet_name"]: s["output_sha256"] for s in manifest["validation"]["sheets"]}
        assert sheets["Year 2009-2010"] == (
            "b9072846dd527e116a8f83e8eb5d07fe1366b3b5ca6af274ca2381f8aecd9220"
        )
        assert sheets["Year 2010-2011"] == (
            "b1cea801cb3c77ec28800a3465e4f7e6359cebd7a7a65ee6fe17fa13ce8fd174"
        )

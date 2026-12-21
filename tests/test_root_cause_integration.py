"""Integration tests: Phase 12 -> Phase 13 reports, determinism, controls & CLI."""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from analytics.anomaly_detection.evaluator import AnomalyEvaluator
from analytics.fault_injection.isolation import DEFAULT_BASELINE_DIR, compute_baseline_fingerprint
from analytics.fault_injection.runner import ScenarioRunner
from analytics.root_cause.analyzer import RootCauseAnalyzer
from analytics.root_cause.cli import main as cli_main


def test_end_to_end_phase12_to_phase13_fault_and_control(tmp_path: Path) -> None:
    pre_fp = compute_baseline_fingerprint(DEFAULT_BASELINE_DIR)
    lab_root = tmp_path / "lab"
    anom_root = tmp_path / "anom"
    rca_root = tmp_path / "rca"

    runner = ScenarioRunner(fault_lab_root=lab_root)
    f08 = runner.run_scenario("F08", run_id="p13_f08", retain_artifacts=True)
    c01 = runner.run_scenario("C01", run_id="p13_c01", retain_artifacts=True)

    anom_ev = AnomalyEvaluator(output_root=anom_root, fault_lab_root=lab_root)
    s_f08, j_f08, _ = anom_ev.evaluate_run(f08.run_id)
    s_c01, j_c01, _ = anom_ev.evaluate_run(c01.run_id)

    rca = RootCauseAnalyzer(output_root=rca_root)
    r1, rj1, rm1 = rca.analyze_report_file(j_f08, investigation_id="rca_f08_1")
    r2, _, _ = rca.analyze_report_file(j_f08, investigation_id="rca_f08_2")
    assert rj1.is_file() and rm1.is_file()
    assert r1.explanation_count >= 1
    assert rca.reports.compare_reports(r1.to_dict(), r2.to_dict())["equivalent"] is True

    rc_ctrl, _, _ = rca.analyze_report_file(j_c01, investigation_id="rca_c01")
    assert rc_ctrl.explanation_count == 0

    # CLI integration checks
    assert cli_main(["--output-root", str(rca_root), "lineage", "M4_WEEKDAY_ROBUST_KPI", "gross_merchandise_sales"]) == 0
    assert cli_main(["--output-root", str(rca_root), "list"]) == 0
    assert cli_main(["--output-root", str(rca_root), "show", "rca_f08_1"]) == 0
    assert cli_main(["--output-root", str(rca_root), "validate", "rca_f08_1"]) == 0
    assert cli_main(["--output-root", str(rca_root), "compare", "rca_f08_1", "rca_f08_2"]) == 0

    # Baseline remains untouched
    assert compute_baseline_fingerprint(DEFAULT_BASELINE_DIR) == pre_fp


def test_insufficient_data_notes_propagated(tmp_path: Path) -> None:
    analyzer = RootCauseAnalyzer(output_root=tmp_path / "rca")
    fake_p12 = {
        "evaluation_id": "e_insuff",
        "dataset_fingerprint": "abc",
        "calibration_fingerprint": "def",
        "overall_status": "INSUFFICIENT_DATA",
        "monitor_results": [],
        "anomalies": [],
        "insufficient_data": [
            {"monitor_id": "M4_WEEKDAY_ROBUST_KPI", "metric_name": "daily_kpis", "sample_size": 1, "minimum_sample_size": 10}
        ],
    }
    rep, _, _ = analyzer.analyze_dict(fake_p12, investigation_id="rca_insuff")
    assert rep.explanation_count == 0
    assert len(rep.insufficient_data_notes) == 1

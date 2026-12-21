"""Integration tests: baseline, backtesting, Phase 10 faults/controls, CLI & immutability."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from analytics.anomaly_detection.cli import main as cli_main
from analytics.anomaly_detection.evaluator import AnomalyEvaluator
from analytics.anomaly_detection.models import AnomalyStatus
from analytics.fault_injection.isolation import DEFAULT_BASELINE_DIR, compute_baseline_fingerprint
from analytics.fault_injection.runner import ScenarioRunner


def test_clean_baseline_and_backtest_and_cli(tmp_path: Path) -> None:
    pre_fp = compute_baseline_fingerprint(DEFAULT_BASELINE_DIR)
    out_root = tmp_path / "anom_out"
    ev = AnomalyEvaluator(output_root=out_root)

    s1, j1, m1 = ev.evaluate_baseline(evaluation_id="anom_base_1")
    s2, _, _ = ev.evaluate_baseline(evaluation_id="anom_base_2")
    assert j1.is_file() and m1.is_file()
    assert s1.calibration_fingerprint == s2.calibration_fingerprint
    assert ev.reports.compare_reports(s1.to_dict(), s2.to_dict())["equivalent"] is True

    bt = ev.backtest()
    assert bt["comparable_days_evaluated"] > 100
    assert bt["evaluation_period"] == "2011-07-01..2011-12-08"

    assert cli_main(["--output-root", str(out_root), "calibrate"]) == 0
    assert cli_main(["--output-root", str(out_root), "list"]) == 0
    assert cli_main(["--output-root", str(out_root), "show", "anom_base_1"]) == 0
    assert cli_main(["--output-root", str(out_root), "validate", "anom_base_1"]) == 0
    assert cli_main(["--output-root", str(out_root), "compare", "anom_base_1", "anom_base_2"]) == 0

    assert compute_baseline_fingerprint(DEFAULT_BASELINE_DIR) == pre_fp


@pytest.mark.parametrize("scenario_id", ["F06", "F08", "F09", "F10"])
def test_applicable_fault_scenarios_detected_statistically(scenario_id: str, tmp_path: Path) -> None:
    lab_root = tmp_path / "lab"
    out_root = tmp_path / "anom_out"
    runner = ScenarioRunner(fault_lab_root=lab_root)
    run_res = runner.run_scenario(scenario_id, run_id=f"p12_{scenario_id.lower()}", retain_artifacts=True)

    ev = AnomalyEvaluator(output_root=out_root, fault_lab_root=lab_root)
    summary, _, _ = ev.evaluate_run(run_res.run_id)
    assert summary.overall_status == AnomalyStatus.ANOMALY
    assert len(summary.anomalies) >= 1


@pytest.mark.parametrize("scenario_id", ["C01", "C02", "C03", "C04", "C05"])
def test_control_scenarios_no_statistical_anomalies(scenario_id: str, tmp_path: Path) -> None:
    lab_root = tmp_path / "lab"
    out_root = tmp_path / "anom_out"
    runner = ScenarioRunner(fault_lab_root=lab_root)
    run_res = runner.run_scenario(scenario_id, run_id=f"p12_{scenario_id.lower()}", retain_artifacts=True)

    ev = AnomalyEvaluator(output_root=out_root, fault_lab_root=lab_root)
    summary, _, _ = ev.evaluate_run(run_res.run_id)
    assert summary.overall_status in (AnomalyStatus.NORMAL, AnomalyStatus.NOT_APPLICABLE, AnomalyStatus.INSUFFICIENT_DATA)
    assert not summary.anomalies

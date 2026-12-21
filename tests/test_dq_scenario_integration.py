"""Integration tests evaluating real Phase 10 outputs for F01-F14 & C01-C05.

Phase 9 ground truth is used strictly as an independent test assertion oracle —
the DQ engine itself inspects only physical Phase 10 artifacts.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from analytics.dq_engine.evaluator import DQEvaluator
from analytics.dq_engine.models import DQStatus, Severity
from analytics.fault_injection.models import ExecutionStatus
from analytics.fault_injection.runner import ScenarioRunner

EXPECTED_FAILED_RULE_BY_FAULT = {
    "F01": "DQ_G8_EXPECTED_BATCH_PRESENT",
    "F02": "DQ_G8_FILE_CHECKSUM_AND_COUNT",
    "F03": "DQ_G8_NO_DUPLICATE_BATCH_SHA256",
    "F04": "DQ_G7_SOURCE_SCHEMA_CONTRACT",
    "F05": "DQ_G5_PRICE_NUMERIC_PARSEABLE",
    "F06": "DQ_G1_CUSTOMER_ID_COMPLETENESS_REGRESSION",
    "F07": "DQ_G7_NO_UNKNOWN_STOCKCODE_IN_VALID_SALE",
    "F08": "DQ_G5_UNIT_PRICE_SOURCE_MATCH",
    "F09": "DQ_G4_G5_NO_COMPENSATING_QTY_PRICE_DRIFT",
    "F10": "DQ_G8_NO_JOIN_FANOUT",
    "F11": "DQ_G8_NO_UNINTENDED_ROW_LOSS",
    "F12": "DQ_G6_EVENT_DATE_MATCHES_RAW",
    "F13": "DQ_G7_WRITEOFF_PRECEDENCE",
    "F14": "DQ_G9_SIMULATED_INGESTION_SLA",
}


@pytest.mark.parametrize("scenario_id", [f"F{i:02d}" for i in range(1, 15)])
def test_fault_scenarios_detected_deterministically(scenario_id: str, tmp_path: Path) -> None:
    lab_root = tmp_path / "fault_lab"
    eval_root = tmp_path / "dq_evals"

    runner = ScenarioRunner(fault_lab_root=lab_root)
    run_res = runner.run_scenario(scenario_id, run_id=f"p11_{scenario_id.lower()}", retain_artifacts=True)
    assert run_res.execution_status == ExecutionStatus.SUCCEEDED

    evaluator = DQEvaluator(output_root=eval_root, fault_lab_root=lab_root)
    summary, jpath, mpath = evaluator.evaluate_run(run_res.run_id)
    assert jpath.is_file() and mpath.is_file()
    assert summary.overall_status == DQStatus.FAIL

    failed_ids = set(summary.findings_summary["failed_rule_ids"])
    expected_rule = EXPECTED_FAILED_RULE_BY_FAULT[scenario_id]
    assert expected_rule in failed_ids

    if scenario_id == "F03":
        r = next(x for x in summary.rule_results if x.rule_id == "DQ_G8_NO_DUPLICATE_BATCH_SHA256")
        assert r.metric_group == "GROUP_8_VOLUME_AND_MISSING_BATCH"
        assert any(m.metric_group == "GROUP_2_EXACT_AND_OVERLAP_DUPLICATES" for m in summary.metrics)
    if scenario_id == "F05":
        assert "DQ_G4_QUANTITY_INTEGRAL" in failed_ids
    if scenario_id == "F07":
        r = next(x for x in summary.rule_results if x.rule_id == "DQ_G7_NO_UNKNOWN_STOCKCODE_IN_VALID_SALE")
        assert r.metric_group == "GROUP_7_SCHEMA_AND_INVOICE_CONSISTENCY"
    if scenario_id == "F13":
        r = next(x for x in summary.rule_results if x.rule_id == "DQ_G7_WRITEOFF_PRECEDENCE")
        assert r.metric_group == "GROUP_7_SCHEMA_AND_INVOICE_CONSISTENCY"
        assert any(m.metric_group == "GROUP_4_INVALID_QUANTITY" for m in summary.metrics)
    if scenario_id == "F14":
        g9_rule = next(r for r in summary.rule_results if r.rule_id == "DQ_G9_SIMULATED_INGESTION_SLA")
        assert g9_rule.observed_value == "16.00"
    if scenario_id == "F09":
        r = next(x for x in summary.rule_results if x.rule_id == "DQ_G4_G5_NO_COMPENSATING_QTY_PRICE_DRIFT")
        assert r.evidence["revenue_invariant"] is True
        assert r.evidence["original_gross_sales"] == "30762.880"

    # Evidence artifacts checksums must verify cleanly
    ev_check = evaluator.reports.validate_evidence_artifacts(summary.to_dict())
    assert ev_check["valid"] is True


@pytest.mark.parametrize("scenario_id", [f"C{i:02d}" for i in range(1, 6)])
def test_control_scenarios_produce_zero_false_positives(scenario_id: str, tmp_path: Path) -> None:
    lab_root = tmp_path / "fault_lab"
    eval_root = tmp_path / "dq_evals"

    runner = ScenarioRunner(fault_lab_root=lab_root)
    run_res = runner.run_scenario(scenario_id, run_id=f"p11_{scenario_id.lower()}", retain_artifacts=True)
    assert run_res.execution_status == ExecutionStatus.SUCCEEDED

    evaluator = DQEvaluator(output_root=eval_root, fault_lab_root=lab_root)
    summary, _, _ = evaluator.evaluate_run(run_res.run_id)
    assert summary.overall_status == DQStatus.PASS
    assert summary.findings_summary["fail_count"] == 0
    assert all(
        r.severity not in (Severity.CRITICAL, Severity.HIGH) or r.status != DQStatus.FAIL
        for r in summary.rule_results
    )

"""Core engine, baseline parity, determinism, safety, and CLI tests for Phase 11."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from analytics.dq_engine.cli import main as cli_main
from analytics.dq_engine.evaluator import DQEvaluator, aggregate_overall_status
from analytics.dq_engine.models import DQEngineError, DQStatus, RuleResult, Severity
from analytics.dq_engine.reports import ReportManager
from analytics.fault_injection.isolation import DEFAULT_BASELINE_DIR, compute_baseline_fingerprint


def test_overall_status_aggregation_rules() -> None:
    r_pass = RuleResult("R1", "G1", "n", DQStatus.PASS, 0, 0, "==", Severity.LOW, {}, "e")
    r_info = RuleResult("R2", "G1", "n", DQStatus.INFORMATIONAL, 1, 1, "==", Severity.LOW, {}, "e")
    r_def = RuleResult("R3", "G9", "n", DQStatus.DEFERRED, None, None, "N/A", Severity.LOW, {}, "e")
    r_fail = RuleResult("R4", "G8", "n", DQStatus.FAIL, 1, 0, "==", Severity.HIGH, {}, "e")

    # Deferred group never fails a clean baseline
    assert aggregate_overall_status([r_pass, r_info, r_def]) == DQStatus.PASS
    assert aggregate_overall_status([r_def]) == DQStatus.DEFERRED
    assert aggregate_overall_status([]) == DQStatus.NOT_APPLICABLE
    assert aggregate_overall_status([r_pass, r_fail, r_def]) == DQStatus.FAIL


def test_clean_baseline_evaluation_parity_and_determinism(tmp_path: Path) -> None:
    pre_fp = compute_baseline_fingerprint(DEFAULT_BASELINE_DIR)
    ev_root = tmp_path / "dq_evals"
    evaluator = DQEvaluator(output_root=ev_root)

    s1, j1, m1 = evaluator.evaluate_baseline(evaluation_id="base_eval_1")
    s2, j2, m2 = evaluator.evaluate_baseline(evaluation_id="base_eval_2")

    assert s1.overall_status == DQStatus.PASS
    assert s1.findings_summary["fail_count"] == 0
    assert s1.findings_summary["failed_by_severity"]["CRITICAL"] == 0
    assert s1.findings_summary["failed_by_severity"]["HIGH"] == 0
    assert "GROUP_9_SIMULATED_FRESHNESS" in s1.deferred_groups
    assert j1.is_file() and m1.is_file()
    assert j2.is_file() and m2.is_file()

    # Exact metric parity checks against Phase 8 & Phase 10
    metric_map = {m.metric_name: m.observed_value for m in s1.metrics}
    assert metric_map["raw_total_row_count"] == 1067371
    assert metric_map["canonical_staging_row_count"] == 1033036
    assert metric_map["cross_sheet_overlap_superseded_count"] == 22523
    assert metric_map["exact_duplicates_removed_after_authority"] == 11812
    assert metric_map["gross_merchandise_sales_total"] == "19641408.820"
    assert metric_map["raw_customer_id_null_count"] == 243007
    assert metric_map["canonical_customer_id_null_count"] == 235151
    assert metric_map["raw_description_null_count"] == 4382
    assert metric_map["canonical_description_null_count"] == 4275
    assert metric_map["primary_original_repeated_pairs"] == 11162
    assert metric_map["primary_original_extra_lines"] == 11612
    assert metric_map["diagnostic_normalized_repeated_pairs"] == 11165
    assert metric_map["diagnostic_normalized_extra_lines"] == 11615
    assert metric_map["cancellation_return_negative_count"] == 17913
    assert metric_map["inventory_adjustment_negative_count"] == 3393
    assert metric_map["raw_price_zero_count"] == 6202
    assert metric_map["raw_price_negative_count"] == 5
    assert metric_map["raw_price_three_decimals_count"] == 18
    assert metric_map["calendar_total_days"] == 739
    assert metric_map["calendar_active_dates"] == 604
    assert metric_map["calendar_closed_days"] == 135
    assert metric_map["multi_country_customer_count"] == 13

    # Determinism across repeated runs
    reports = ReportManager(ev_root)
    d1 = reports.load_report("base_eval_1")
    d2 = reports.load_report("base_eval_2")
    cmp_res = reports.compare_reports(d1, d2)
    assert cmp_res["equivalent"] is True
    assert all(cmp_res["checks"].values())

    # Inputs remained immutable
    assert compute_baseline_fingerprint(DEFAULT_BASELINE_DIR) == pre_fp


def test_malformed_artifact_and_cli_commands(tmp_path: Path) -> None:
    ev_root = tmp_path / "cli_evals"
    bad_json = tmp_path / "bad.json"
    bad_json.write_text("{not valid json", encoding="utf-8")

    evaluator = DQEvaluator(output_root=ev_root)
    with pytest.raises(DQEngineError, match="Malformed JSON"):
        evaluator.evaluate_artifact(bad_json)

    assert cli_main(["--output-root", str(ev_root), "evaluate-baseline", "--evaluation-id", "cli_base_1"]) == 0
    assert cli_main(["--output-root", str(ev_root), "list"]) == 0
    assert cli_main(["--output-root", str(ev_root), "show", "cli_base_1"]) == 0
    assert cli_main(["--output-root", str(ev_root), "validate", "cli_base_1"]) == 0
    assert cli_main(["--output-root", str(ev_root), "evaluate-artifact", str(bad_json)]) == 1

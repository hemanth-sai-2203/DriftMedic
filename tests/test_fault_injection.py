"""Comprehensive offline test suite for Phase 10 fault injection & replay framework.

Tests run completely offline without Neon network connections or external APIs.
Scenario executions operate on the immutable Phase 3 JSONL.GZ baseline and write
all experimental fixtures/manifests strictly inside pytest's temporary directories.
"""

from __future__ import annotations

import copy
import json
import sys
from decimal import Decimal
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from analytics.fault_injection.catalogue import CatalogueManager
from analytics.fault_injection.cli import main as cli_main
from analytics.fault_injection.isolation import (
    DEFAULT_BASELINE_DIR,
    IsolationManager,
    PROTECTED_DEV_BRANCH_ID,
    PROTECTED_PRODUCTION_BRANCH_ID,
    compute_baseline_fingerprint,
    verify_neon_branch_policy,
)
from analytics.fault_injection.manifests import ManifestManager
from analytics.fault_injection.models import (
    ExecutionStatus,
    FaultInjectionError,
    InjectorOutput,
    IsolationError,
)
from analytics.fault_injection.replay import ReplayManager
from analytics.fault_injection.runner import ScenarioRunner


@pytest.fixture(scope="module")
def baseline_pre_fingerprint() -> dict:
    return compute_baseline_fingerprint(DEFAULT_BASELINE_DIR)


def test_catalogue_loading_and_rejections(tmp_path: Path) -> None:
    cat = CatalogueManager()
    assert len(cat.list_scenarios()) == 19
    assert len(cat.list_scenarios(scenario_type="FAULT")) == 14
    assert len(cat.list_scenarios(scenario_type="CONTROL")) == 5

    with pytest.raises(FaultInjectionError, match="Unknown scenario_id"):
        cat.get("F99")

    bad_cat = tmp_path / "bad_catalogue.yaml"
    bad_cat.write_text("scenarios: []\n", encoding="utf-8")
    with pytest.raises(FaultInjectionError):
        CatalogueManager(bad_cat)


def test_protected_paths_and_neon_branch_guards(tmp_path: Path) -> None:
    iso = IsolationManager(fault_lab_root=tmp_path / "fault_lab", baseline_dir=DEFAULT_BASELINE_DIR)
    cat = CatalogueManager()
    f01 = cat.get("F01")

    for protected in (
        Path("data/raw"),
        Path("data/processed/raw"),
        Path("analytics/config"),
        Path("analytics/dbt"),
    ):
        with pytest.raises(IsolationError, match="protected path"):
            iso.assert_path_not_protected(protected)

    with pytest.raises(IsolationError, match="Path traversal"):
        iso.assert_path_not_protected(tmp_path / ".." / "escape")

    with pytest.raises(IsolationError, match="Forbidden target branch"):
        verify_neon_branch_policy(
            execution_backend="neon_child_branch",
            target_branch_id=PROTECTED_PRODUCTION_BRANCH_ID,
        )
    with pytest.raises(IsolationError, match="Forbidden target branch"):
        verify_neon_branch_policy(
            execution_backend="neon_child_branch",
            target_branch_id=PROTECTED_DEV_BRANCH_ID,
        )

    # Workspace creation & verified-marker cleanup safety
    ctx = iso.create_workspace(run_id="test_ws_01", scenario=f01, retain_artifacts=False)
    assert ctx.workspace_dir.is_dir()
    assert ctx.ownership_marker_path.is_file()
    iso.cleanup_workspace(ctx.workspace_dir)
    assert not ctx.workspace_dir.exists()

    # Cleanup refuses directories lacking ownership marker
    unowned = tmp_path / "fault_lab" / "unowned_dir"
    unowned.mkdir(parents=True)
    with pytest.raises(IsolationError, match="missing framework ownership marker"):
        iso.cleanup_workspace(unowned)
    assert unowned.exists()


def test_failure_and_validation_failed_states(tmp_path: Path) -> None:
    runner = ScenarioRunner(fault_lab_root=tmp_path / "fault_lab")

    def boom_injector(scenario, context, bundle):
        (context.workspace_dir / "partial.tmp").write_text("partial", encoding="utf-8")
        raise RuntimeError("Simulated injection crash")

    res_fail = runner.run_scenario(
        "F01",
        run_id="run_fail_01",
        retain_artifacts=True,
        _injector_override=boom_injector,
    )
    assert res_fail.execution_status == ExecutionStatus.FAILED
    assert res_fail.workspace_dir is None  # cleaned up on crash
    assert res_fail.manifest["error_details"]["exception_type"] == "RuntimeError"
    ManifestManager.validate_manifest_schema(res_fail.manifest)

    def bad_oracle_injector(scenario, context, bundle):
        return InjectorOutput(
            selected_record_count=0,
            selected_record_identifiers=[],
            injection_parameters={},
            injection_operations=[],
            output_artifacts=[],
            pre_injection_metrics={},
            post_injection_metrics={},
            expected_outcome={},
            validation_results={"oracle_passed": False, "reason": "oracle mismatch"},
        )

    res_vfail = runner.run_scenario(
        "F01",
        run_id="run_vfail_01",
        retain_artifacts=True,
        _injector_override=bad_oracle_injector,
    )
    assert res_vfail.execution_status == ExecutionStatus.VALIDATION_FAILED
    assert res_vfail.manifest["error_details"]["reason"] == "Scenario validation oracle evaluated to False."

    # Duplicate run_id is rejected
    with pytest.raises(FaultInjectionError, match="Duplicate execution run_id"):
        runner.run_scenario("F01", run_id="run_vfail_01")


@pytest.mark.parametrize(
    "scenario_id",
    [f"F{i:02d}" for i in range(1, 15)] + [f"C{i:02d}" for i in range(1, 6)],
)
def test_execute_all_19_scenarios_with_oracles(
    scenario_id: str,
    tmp_path: Path,
    baseline_pre_fingerprint: dict,
) -> None:
    lab_root = tmp_path / "fault_lab"
    runner = ScenarioRunner(fault_lab_root=lab_root)
    res = runner.run_scenario(scenario_id, run_id=f"it_{scenario_id.lower()}", retain_artifacts=True)

    assert res.execution_status == ExecutionStatus.SUCCEEDED
    ManifestManager.validate_manifest_schema(res.manifest)
    assert res.manifest["validation_results"]["oracle_passed"] is True
    assert res.manifest["isolation_verification"]["baseline_unchanged"] is True

    # Scenario-specific semantic assertions
    post = res.manifest["post_injection_metrics"]
    pre = res.manifest["pre_injection_metrics"]

    if scenario_id == "F01":
        assert post["available_batch_count"] == 0
        assert post["day_activity_status"] == "MISSING_BATCH"
        assert res.manifest["selected_record_count"] == 2179
    elif scenario_id == "F02":
        assert post["actual_rows"] == 250000
        assert post["dropped_rows"] == 291910
        assert post["checksum_match"] is False
    elif scenario_id == "F03":
        assert post["distinct_batch_ids_sharing_sha256"] == 2
        assert post["canonical_staging_row_count"] == 1033036
    elif scenario_id == "F04":
        assert "InvoiceDate" in post["missing_expected_headers"]
        assert "Price" in post["missing_expected_headers"]
        assert "Invoice_Date" in post["unexpected_headers"]
    elif scenario_id == "F05":
        assert res.manifest["selected_record_count"] == 50
        assert post["raw_price_parse_error_count"] == 25
        assert post["raw_quantity_non_integral_count"] == 25
    elif scenario_id == "F06":
        assert res.manifest["selected_record_count"] == 1000
        assert post["raw_customer_id_null_count"] == pre["raw_customer_id_null_count"] + 1000
        assert post["oct12_kpis"] == pre["oct12_kpis"]
    elif scenario_id == "F07":
        assert "Z999_UNKN" in post["unknown_stockcodes_distinct"]
        assert post["leaked_unknown_into_valid_sale"] == 10
    elif scenario_id == "F08":
        assert Decimal(post["gross_merchandise_sales"]) == Decimal(pre["gross_merchandise_sales"]) * Decimal("100")
        assert post["invoice_count"] == 86
    elif scenario_id == "F09":
        assert res.manifest["selected_record_count"] == 1995
        assert Decimal(pre["gross_merchandise_sales"]) == Decimal("30762.880")
        assert Decimal(post["gross_merchandise_sales"]) == Decimal("30762.880")
        assert post["gross_quantity_sold"] == 175900
        assert Decimal(post["average_selling_price"]) == Decimal("0.174888")
        assert post["slice_three_decimal_price_count"] > pre["slice_three_decimal_price_count"]
    elif scenario_id == "F10":
        assert post["transaction_line_count"] == 3990
        assert post["invoice_count"] == 86
        assert Decimal(post["gross_merchandise_sales"]) == Decimal("61525.760")
    elif scenario_id == "F11":
        assert pre["transaction_line_count"] == 1003134
        assert post["transaction_line_count"] == 776498
        assert res.manifest["selected_record_count"] == 226636
    elif scenario_id == "F12":
        assert res.manifest["selected_record_count"] == 2179
        assert post["oct12_day_activity_status"] == "MISSING_BATCH"
        assert post["event_date_vs_raw_mismatch_count"] == 2179
    elif scenario_id == "F13":
        assert pre["INVENTORY_ADJUSTMENT"] == 3393
        assert post["INVENTORY_ADJUSTMENT"] == 0
        assert pre["ZERO_PRICE_LINE"] == 2563
        assert post["ZERO_PRICE_LINE"] == 5956
    elif scenario_id == "F14":
        assert Decimal(post["ingestion_delay_hours"]) == Decimal("16.00")
        assert Decimal(post["sla_threshold_hours"]) == Decimal("4.00")
        assert post["sla_breached"] is True
    elif scenario_id == "C01":
        assert post["raw_customer_id_null_count"] == 243007
        assert post["canonical_customer_id_null_count"] == 235151
    elif scenario_id == "C02":
        assert post["cancellation_return_count"] == 17913
        assert post["inventory_adjustment_count"] == 3393
    elif scenario_id == "C03":
        assert post["primary_original_repeated_pairs"] == 11162
        assert post["primary_original_extra_lines"] == 11612
        assert post["diagnostic_normalized_repeated_pairs"] == 11165
    elif scenario_id == "C04":
        assert post["closed_days_count"] == 135
        assert Decimal(post["special_saturday_2009_12_05_kpis"]["gross_merchandise_sales"]) == Decimal("9803.050")
    elif scenario_id == "C05":
        assert post["is_partial_boundary_day"] is True
        assert post["is_full_day_comparable"] is False
        assert Decimal(post["gross_merchandise_sales"]) == Decimal("198094.640")

    # Baseline remains byte-for-byte identical after every run
    assert compute_baseline_fingerprint(DEFAULT_BASELINE_DIR) == baseline_pre_fingerprint


def test_deterministic_replay_compare_and_changed_baseline_rejection(tmp_path: Path) -> None:
    lab_root = tmp_path / "fault_lab"
    # Copy a tiny baseline dir to test changed/missing baseline rejection without touching real baseline
    mini_base = tmp_path / "mini_baseline"
    mini_base.mkdir()
    # Use real baseline for run & replay equivalence first
    mgr = ReplayManager(fault_lab_root=lab_root)
    r1 = mgr.runner.run_scenario("F09", run_id="f09_orig")
    before_bytes = r1.manifest_path.read_bytes()

    r2 = mgr.replay_run("f09_orig", new_run_id="f09_replay")
    assert r2.execution_status == ExecutionStatus.SUCCEEDED
    # Previous manifest untouched
    assert r1.manifest_path.read_bytes() == before_bytes

    comp = mgr.compare_runs("f09_orig", "f09_replay")
    assert comp["data_equivalent"] is True
    assert all(comp["checks"].values())
    assert comp["expected_run_metadata_differences"]["run_id"] == ("f09_orig", "f09_replay")

    val_rep = mgr.validate_run("f09_replay")
    assert val_rep["valid"] is True
    assert val_rep["all_retained_artifacts_valid"] is True

    # Changed baseline must block replay
    fake_base = tmp_path / "fake_base"
    fake_base.mkdir()
    (fake_base / "manifest.json").write_text('{"source":{"sha256":"0"}}', encoding="utf-8")
    mgr_changed = ReplayManager(baseline_dir=fake_base, fault_lab_root=lab_root)
    with pytest.raises(FaultInjectionError, match="Baseline changed since run"):
        mgr_changed.replay_run("f09_orig", new_run_id="f09_blocked")

    # Missing baseline dir must block replay
    mgr_missing = ReplayManager(baseline_dir=tmp_path / "nonexistent", fault_lab_root=lab_root)
    with pytest.raises(FaultInjectionError, match="does not exist"):
        mgr_missing.replay_run("f09_orig", new_run_id="f09_missing")


def test_cli_end_to_end(tmp_path: Path) -> None:
    lab_root = tmp_path / "cli_lab"
    common = ["--artifacts-root", str(lab_root)]

    assert cli_main([*common, "list", "--type", "FAULT"]) == 0
    assert cli_main([*common, "plan", "F08"]) == 0
    assert cli_main([*common, "run", "F08", "--run-id", "cli_f08_1"]) == 0
    assert cli_main([*common, "replay", "cli_f08_1", "--new-run-id", "cli_f08_2", "--cleanup-workspace"]) == 0
    assert cli_main([*common, "compare", "cli_f08_1", "cli_f08_2"]) == 0
    assert cli_main([*common, "validate", "cli_f08_1"]) == 0

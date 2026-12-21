"""Integration tests for Phase 15 Option A offline fixture sandbox runner and CLI."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from analytics.remediation.dry_run import execute_dry_run
from analytics.remediation.models import ActionStatus
from analytics.remediation.recommender import RemediationRecommender
from analytics.remediation.reports import RemediationReportManager
from analytics.remediation.workflow import apply_approval, transition_status
from analytics.root_cause.analyzer import RootCauseAnalyzer
from analytics.sandbox.adapters.offline_fixture import OfflineFixtureSandboxAdapter
from analytics.sandbox.artifacts import ArtifactBundleManager
from analytics.sandbox.cli import main as sandbox_cli
from analytics.sandbox.models import SandboxError, SandboxStatus
from analytics.sandbox.runner import OfflineSandboxRunner

DS_FP = "e5892c00fed3c3e22c274aa05cbc35096e368e2ce28cef984815fe5dde96ced1"


def _build_ready_bundle(tmp_path: Path, monitor_id: str, *, role: str = "senior_data_engineer"):
    p12_data = {
        "evaluation_id": f"eval_{monitor_id}",
        "dataset_fingerprint": DS_FP,
        "calibration_fingerprint": "cal_sbx",
        "ruleset_or_detector_version": "1.0.0",
        "started_at_utc": "2026-12-21T00:00:00+00:00",
        "completed_at_utc": "2026-12-21T00:00:01+00:00",
        "overall_status": "ANOMALY",
        "monitor_results": [],
        "anomalies": [
            {
                "anomaly_id": f"anom_{monitor_id}",
                "monitor_id": monitor_id,
                "metric_name": "test_metric",
                "status": "ANOMALY",
                "severity": "CRITICAL" if monitor_id.startswith("M3") else "WARNING",
                "observed_value": 1.0,
                "baseline_value": 0.1,
                "score": 1.0,
                "threshold": 0.25,
                "evidence": {"psi": 1.0},
            }
        ],
        "insufficient_data": [],
        "informational_results": [],
        "evidence_artifacts": [],
    }
    p12_path = tmp_path / monitor_id / "p12.json"
    p12_path.parent.mkdir(parents=True, exist_ok=True)
    p12_path.write_text(json.dumps(p12_data, indent=2), encoding="utf-8")

    _, p13_path, _ = RootCauseAnalyzer(output_root=tmp_path / monitor_id / "rca").analyze_dict(
        p12_data, investigation_id=f"rca_{monitor_id}"
    )
    plan = RemediationRecommender().recommend_from_investigation(
        p13_path, plan_id=f"plan_{monitor_id}"
    )
    rec = plan.recommendations[0]
    transition_status(rec, ActionStatus.PENDING_APPROVAL, actor="submitter_u", reason="Submit.")
    apply_approval(rec, approver_id="approver_u", approver_role=role, decision="APPROVED", reason="OK.")
    execute_dry_run(rec)
    transition_status(rec, ActionStatus.READY_FOR_EXECUTION, actor="approver_u", reason="Ready.")

    p14_path, _ = RemediationReportManager(output_root=tmp_path / monitor_id / "plans").save_plan(plan)
    bundle, bundle_path = ArtifactBundleManager(sandbox_root=tmp_path / "sbx").create_bundle(
        evaluation_path=p12_path,
        investigation_path=p13_path,
        remediation_plan_path=p14_path,
    )
    return bundle, bundle_path, rec.recommendation_id


@pytest.mark.parametrize(
    "monitor_id",
    [
        "M1_INVOICE_REVENUE_DISTRIBUTION",
        "M2_QUANTITY_DISTRIBUTION",
        "M3_UNIT_PRICE_DISTRIBUTION",
        "M4_WEEKDAY_ROBUST_KPI",
        "M5_CUSTOMER_ID_NULL_RATE",
    ],
)
def test_all_five_monitors_verify_in_offline_sandbox(tmp_path: Path, monitor_id: str) -> None:
    _, bundle_path, rec_id = _build_ready_bundle(tmp_path, monitor_id)
    runner = OfflineSandboxRunner(sandbox_root=tmp_path / "sbx")
    result, result_path = runner.run_verification(
        bundle_path=bundle_path,
        recommendation_id=rec_id,
        executor_id="executor_u",
        cleanup_on_success=True,
    )
    assert result.status == SandboxStatus.SANDBOX_VERIFIED
    assert result.data_modified is False
    assert result.live_execution_enabled is False
    assert result.action_execution_enabled is False
    assert result.validation_delta.baseline_unchanged is True
    assert result_path.is_file()
    if monitor_id == "M3_UNIT_PRICE_DISTRIBUTION":
        assert result.validation_delta.decimal_precision_verified is True


def test_protected_path_rejected_by_adapter() -> None:
    adapter = OfflineFixtureSandboxAdapter()
    with pytest.raises(SandboxError, match="protected path"):
        adapter.validate_target(REPO_ROOT / "data" / "raw")


def test_sandbox_cli_end_to_end(tmp_path: Path, capsys) -> None:
    _, bundle_path, rec_id = _build_ready_bundle(tmp_path, "M4_WEEKDAY_ROBUST_KPI")
    sbx_root = tmp_path / "sbx"

    assert sandbox_cli(["--sandbox-root", str(sbx_root), "verify-bundle", str(bundle_path)]) == 0
    assert json.loads(capsys.readouterr().out)["valid"] is True

    assert (
        sandbox_cli(
            [
                "--sandbox-root",
                str(sbx_root),
                "check-readiness",
                str(bundle_path),
                rec_id,
                "--executor-id",
                "executor_cli",
            ]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["ready"] is True

    assert (
        sandbox_cli(
            [
                "--sandbox-root",
                str(sbx_root),
                "run-offline",
                str(bundle_path),
                rec_id,
                "--executor-id",
                "executor_cli",
                "--cleanup",
            ]
        )
        == 0
    )
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "SANDBOX_VERIFIED"
    assert out["data_modified"] is False
    assert out["live_execution_enabled"] is False
    assert out["action_execution_enabled"] is False

    assert sandbox_cli(["--sandbox-root", str(sbx_root), "list"]) == 0
    assert len(json.loads(capsys.readouterr().out)) == 1

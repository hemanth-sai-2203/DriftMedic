"""Tests for Phase 15 unified artifact bundle creation and SHA-256 verification."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from analytics.remediation.recommender import RemediationRecommender
from analytics.remediation.reports import RemediationReportManager
from analytics.root_cause.analyzer import RootCauseAnalyzer
from analytics.sandbox.artifacts import ArtifactBundleManager
from analytics.sandbox.models import SandboxError

DS_FP = "e5892c00fed3c3e22c274aa05cbc35096e368e2ce28cef984815fe5dde96ced1"


def _create_phase_chain(tmp_path: Path, *, eval_id: str = "eval_bnd_1", monitor_id: str = "M1_INVOICE_REVENUE_DISTRIBUTION"):
    p12_data = {
        "evaluation_id": eval_id,
        "dataset_fingerprint": DS_FP,
        "calibration_fingerprint": "cal_bnd_1",
        "ruleset_or_detector_version": "1.0.0",
        "started_at_utc": "2026-12-21T00:00:00+00:00",
        "completed_at_utc": "2026-12-21T00:00:01+00:00",
        "overall_status": "ANOMALY",
        "monitor_results": [],
        "anomalies": [
            {
                "anomaly_id": "anom_1",
                "monitor_id": monitor_id,
                "metric_name": "invoice_revenue_psi",
                "status": "ANOMALY",
                "severity": "WARNING",
                "observed_value": 0.55,
                "baseline_value": 0.05,
                "score": 0.55,
                "threshold": 0.25,
                "evidence": {"psi": 0.55},
            }
        ],
        "insufficient_data": [],
        "informational_results": [],
        "evidence_artifacts": [],
    }
    tmp_path.mkdir(parents=True, exist_ok=True)
    p12_path = tmp_path / "p12.json"
    p12_path.write_text(json.dumps(p12_data, indent=2), encoding="utf-8")

    _, p13_path, _ = RootCauseAnalyzer(output_root=tmp_path / "rca").analyze_dict(
        p12_data, investigation_id=f"rca_{eval_id}"
    )
    plan = RemediationRecommender().recommend_from_investigation(p13_path, plan_id=f"plan_{eval_id}")
    p14_path, _ = RemediationReportManager(output_root=tmp_path / "plans").save_plan(plan)
    return p12_path, p13_path, p14_path


def test_bundle_creation_determinism_and_integrity_disclaimer(tmp_path: Path) -> None:
    p12, p13, p14 = _create_phase_chain(tmp_path)
    mgr = ArtifactBundleManager(sandbox_root=tmp_path / "sbx")

    m1, b1 = mgr.create_bundle(evaluation_path=p12, investigation_path=p13, remediation_plan_path=p14)
    m2, b2 = mgr.create_bundle(evaluation_path=p12, investigation_path=p13, remediation_plan_path=p14)
    assert m1.bundle_id == m2.bundle_id
    assert b1 == b2
    assert "do NOT constitute authenticated tamper protection" in m1.checksum_integrity_note

    verified = mgr.verify_bundle(b1)
    assert verified.bundle_id == m1.bundle_id


def test_bundle_detects_upstream_modification(tmp_path: Path) -> None:
    p12, p13, p14 = _create_phase_chain(tmp_path)
    mgr = ArtifactBundleManager(sandbox_root=tmp_path / "sbx")
    _, bp = mgr.create_bundle(evaluation_path=p12, investigation_path=p13, remediation_plan_path=p14)

    # Simulate accidental modification / drift on Phase 12 artifact
    p12.write_text(p12.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    with pytest.raises(SandboxError, match="Checksum mismatch"):
        mgr.verify_bundle(bp)


def test_bundle_rejects_mismatched_phase_linkage(tmp_path: Path) -> None:
    p12_a, p13_a, _ = _create_phase_chain(tmp_path / "a", eval_id="eval_a")
    _, _, p14_b = _create_phase_chain(tmp_path / "b", eval_id="eval_b")
    mgr = ArtifactBundleManager(sandbox_root=tmp_path / "sbx")
    with pytest.raises(SandboxError, match="references investigation"):
        mgr.create_bundle(evaluation_path=p12_a, investigation_path=p13_a, remediation_plan_path=p14_b)

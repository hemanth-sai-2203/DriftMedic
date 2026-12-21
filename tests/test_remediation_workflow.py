"""Unit tests for Phase 14 recommender, approval state machine, and dry-run safeguards."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from analytics.remediation.dry_run import execute_dry_run
from analytics.remediation.models import ActionStatus, RemediationError
from analytics.remediation.recommender import RemediationRecommender
from analytics.remediation.workflow import apply_approval, transition_status


def _sample_investigation(explanations: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "investigation_id": "inv_test_001",
        "source_evaluation_id": "eval_test_001",
        "dataset_fingerprint": "e5892c00fed3c3e22c274aa05cbc35096e368e2ce28cef984815fe5dde96ced1",
        "calibration_fingerprint": "cal_fp_001",
        "engine_version": "1.0.0",
        "started_at_utc": "2026-01-01T00:00:00+00:00",
        "completed_at_utc": "2026-01-01T00:00:01+00:00",
        "source_overall_status": "ANOMALIES_DETECTED",
        "explanation_count": len(explanations),
        "explanations": explanations,
        "insufficient_data_notes": [],
    }


def _valid_explanation(
    *,
    explanation_id: str = "exp_m3_001",
    monitor_id: str = "M3_UNIT_PRICE_DISTRIBUTION",
    metric_name: str = "unit_price_psi",
    status: str = "ANOMALY",
    severity: str = "CRITICAL",
    certainty_level: str = "STATISTICALLY_SUPPORTED_EXPLANATION",
    evidence: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "explanation_id": explanation_id,
        "anomaly_id": "anom_001",
        "monitor_id": monitor_id,
        "metric_name": metric_name,
        "status": status,
        "severity": severity,
        "observed_value": 0.91,
        "baseline_value": 0.05,
        "score": 0.91,
        "threshold": 0.25,
        "evaluation_period": "2011-10-12",
        "baseline_period": "2009-12-01..2011-06-30",
        "summary": "Unit price PSI exceeded threshold.",
        "directly_observed_evidence": (
            [{"fact": "Observed unit_price_psi = 0.91 vs threshold 0.25."}]
            if evidence is None
            else evidence
        ),
        "statistically_supported_explanations": ["Significant distribution shift."],
        "possible_contributing_factors": ["Price scaling defect"],
        "unknown_or_unverified_causes": ["Upstream ERP feed not available"],
        "lineage": {"unavailable_segments": ["External ERP pricing feed UNAVAILABLE"]},
        "certainty_level": certainty_level,
    }


def test_insufficient_evidence_explanations_are_skipped_explicitly() -> None:
    inv = _sample_investigation(
        [
            _valid_explanation(explanation_id="exp_empty", evidence=[]),
            _valid_explanation(
                explanation_id="exp_unverified",
                certainty_level="UNKNOWN_OR_UNVERIFIED",
            ),
            _valid_explanation(
                explanation_id="exp_insuff",
                status="INSUFFICIENT_DATA",
            ),
            _valid_explanation(explanation_id="exp_ok"),
        ]
    )
    plan = RemediationRecommender().recommend_from_investigation(inv)
    assert plan.recommendation_count == 1
    assert plan.recommendations[0].source_explanation_id == "exp_ok"
    assert len(plan.skipped_insufficient_evidence) == 3
    skipped_ids = {s["explanation_id"] for s in plan.skipped_insufficient_evidence}
    assert skipped_ids == {"exp_empty", "exp_unverified", "exp_insuff"}


def test_full_approval_and_dry_run_lifecycle() -> None:
    inv = _sample_investigation([_valid_explanation()])
    plan = RemediationRecommender().recommend_from_investigation(inv)
    rec = plan.recommendations[0]
    assert rec.status == ActionStatus.PROPOSED
    assert rec.risk_assessment.auto_approval_allowed is False

    # Direct dry run before approval must fail
    with pytest.raises(RemediationError, match="requires status APPROVED"):
        execute_dry_run(rec)

    transition_status(
        rec,
        ActionStatus.PENDING_APPROVAL,
        actor="alice",
        reason="Submitted for senior review.",
    )
    assert rec.status == ActionStatus.PENDING_APPROVAL

    # Unauthorized role for HIGH risk action must fail
    with pytest.raises(RemediationError, match="not authorized"):
        apply_approval(
            rec,
            approver_id="bob",
            approver_role="data_engineer",
            decision="APPROVED",
            reason="Attempting unauthorized approval.",
        )

    apply_approval(
        rec,
        approver_id="carol",
        approver_role="senior_data_engineer",
        decision="APPROVED",
        reason="Approved for offline dry-run verification.",
    )
    assert rec.status == ActionStatus.APPROVED
    assert len(rec.approval_history) == 1

    dr = execute_dry_run(rec)
    assert dr.preconditions_passed is True
    assert dr.data_modified is False
    assert dr.execution_enabled is False
    assert rec.status == ActionStatus.DRY_RUN_COMPLETED

    transition_status(
        rec,
        ActionStatus.READY_FOR_EXECUTION,
        actor="carol",
        reason="Dry run verified; queued for future execution phase.",
    )
    assert rec.status == ActionStatus.READY_FOR_EXECUTION

    # Terminal state rejects further transitions
    with pytest.raises(RemediationError, match="Invalid transition"):
        transition_status(
            rec,
            ActionStatus.CANCELLED,
            actor="carol",
            reason="Should fail from terminal state.",
        )


def test_rejection_records_reason_and_blocks_dry_run() -> None:
    inv = _sample_investigation(
        [
            _valid_explanation(
                explanation_id="exp_m1",
                monitor_id="M1_INVOICE_REVENUE_DISTRIBUTION",
                metric_name="top_1_revenue_share",
                severity="WARNING",
            )
        ]
    )
    plan = RemediationRecommender().recommend_from_investigation(inv)
    rec = plan.recommendations[0]
    transition_status(
        rec, ActionStatus.PENDING_APPROVAL, actor="alice", reason="Submit for triage."
    )
    apply_approval(
        rec,
        approver_id="dave",
        approver_role="data_engineer",
        decision="REJECTED",
        reason="Legitimate wholesale invoice confirmed manually.",
    )
    assert rec.status == ActionStatus.REJECTED
    assert rec.failure_or_rejection_reason == "Legitimate wholesale invoice confirmed manually."
    with pytest.raises(RemediationError, match="requires status APPROVED"):
        execute_dry_run(rec)

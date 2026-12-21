"""Tests for Phase 15 local policy, role checks, TTL expiry, and separation of duties."""

from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from analytics.remediation.dry_run import execute_dry_run
from analytics.remediation.models import ACTION_EXECUTION_ENABLED, ActionStatus
from analytics.remediation.recommender import RemediationRecommender
from analytics.remediation.workflow import apply_approval, transition_status
from analytics.sandbox.models import (
    SANDBOX_LIVE_EXECUTION_ENABLED,
    SandboxError,
    SandboxPolicyConfig,
)
from analytics.sandbox.policy import SandboxPolicyEnforcer


def _ready_recommendation(
    *,
    monitor_id: str = "M1_INVOICE_REVENUE_DISTRIBUTION",
    severity: str = "WARNING",
    submitter: str = "submitter_1",
    approver: str = "approver_1",
    role: str = "data_engineer",
):
    inv = {
        "investigation_id": "inv_p15",
        "source_evaluation_id": "eval_p15",
        "dataset_fingerprint": "e5892c00fed3c3e22c274aa05cbc35096e368e2ce28cef984815fe5dde96ced1",
        "calibration_fingerprint": "cal_p15",
        "engine_version": "1.0.0",
        "started_at_utc": "2026-12-21T00:00:00+00:00",
        "completed_at_utc": "2026-12-21T00:00:01+00:00",
        "source_overall_status": "ANOMALIES_DETECTED",
        "explanation_count": 1,
        "insufficient_data_notes": [],
        "explanations": [
            {
                "explanation_id": "exp_p15",
                "anomaly_id": "anom_p15",
                "monitor_id": monitor_id,
                "metric_name": "metric_x",
                "status": "ANOMALY",
                "severity": severity,
                "observed_value": 1.0,
                "baseline_value": 0.1,
                "score": 1.0,
                "threshold": 0.25,
                "evaluation_period": "2011-10-12",
                "baseline_period": "2009-12-01..2011-06-30",
                "summary": "Flagged.",
                "directly_observed_evidence": [{"fact": "Direct fact."}],
                "statistically_supported_explanations": [],
                "possible_contributing_factors": [],
                "unknown_or_unverified_causes": [],
                "lineage": {"unavailable_segments": []},
                "certainty_level": "STATISTICALLY_SUPPORTED_EXPLANATION",
            }
        ],
    }
    plan = RemediationRecommender().recommend_from_investigation(inv)
    rec = plan.recommendations[0]
    transition_status(rec, ActionStatus.PENDING_APPROVAL, actor=submitter, reason="Submit.")
    apply_approval(rec, approver_id=approver, approver_role=role, decision="APPROVED", reason="OK.")
    execute_dry_run(rec)
    transition_status(rec, ActionStatus.READY_FOR_EXECUTION, actor=approver, reason="Dry run passed.")
    return rec


def test_execution_flags_remain_disabled() -> None:
    assert ACTION_EXECUTION_ENABLED is False
    assert SANDBOX_LIVE_EXECUTION_ENABLED is False
    SandboxPolicyEnforcer().assert_execution_flags_safe()


def test_distinct_submitter_approver_executor_required() -> None:
    rec = _ready_recommendation(submitter="alice", approver="bob")
    enforcer = SandboxPolicyEnforcer()
    now_iso = datetime.now(timezone.utc).replace(microsecond=0).isoformat()

    # Executor matches submitter -> rejected
    with pytest.raises(SandboxError, match="Separation-of-duties"):
        enforcer.check_readiness(rec=rec, executor_id="alice", plan_completed_at_utc=now_iso)

    # Executor matches approver -> rejected
    with pytest.raises(SandboxError, match="Separation-of-duties"):
        enforcer.check_readiness(rec=rec, executor_id="bob", plan_completed_at_utc=now_iso)

    # Submitter == approver -> rejected
    same_rec = _ready_recommendation(submitter="alice", approver="alice")
    with pytest.raises(SandboxError, match="Separation-of-duties"):
        enforcer.check_readiness(rec=same_rec, executor_id="charlie", plan_completed_at_utc=now_iso)

    # All distinct -> allowed
    identities = enforcer.check_readiness(rec=rec, executor_id="charlie", plan_completed_at_utc=now_iso)
    assert identities["submitter_id"] == "alice"
    assert identities["approver_id"] == "bob"
    assert identities["executor_id"] == "charlie"


def test_expired_plan_rejected() -> None:
    rec = _ready_recommendation()
    old_time = (datetime.now(timezone.utc) - timedelta(hours=200)).replace(microsecond=0).isoformat()
    enforcer = SandboxPolicyEnforcer(SandboxPolicyConfig(max_plan_age_hours=24))
    with pytest.raises(SandboxError, match="expired"):
        enforcer.check_readiness(rec=rec, executor_id="charlie", plan_completed_at_utc=old_time)


def test_data_mutation_policy_refused() -> None:
    enforcer = SandboxPolicyEnforcer(SandboxPolicyConfig(allow_data_mutation=True))
    with pytest.raises(SandboxError, match="allow_data_mutation must be False"):
        enforcer.assert_execution_flags_safe()

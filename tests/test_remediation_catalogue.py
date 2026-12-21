"""Unit tests for Phase 14 remediation action catalogue and risk assessment."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from analytics.remediation.catalogue import (
    ACTION_CATALOGUE,
    MONITOR_TO_DEFAULT_ACTION,
    action_for_monitor,
    get_action,
)
from analytics.remediation.models import (
    ACTION_EXECUTION_ENABLED,
    RemediationError,
    RiskLevel,
)
from analytics.remediation.risk import assess_action_risk

EXPECTED_MONITORS = (
    "M1_INVOICE_REVENUE_DISTRIBUTION",
    "M2_QUANTITY_DISTRIBUTION",
    "M3_UNIT_PRICE_DISTRIBUTION",
    "M4_WEEKDAY_ROBUST_KPI",
    "M5_CUSTOMER_ID_NULL_RATE",
)


def test_execution_hard_disabled() -> None:
    assert ACTION_EXECUTION_ENABLED is False


def test_all_five_monitor_families_mapped() -> None:
    assert set(MONITOR_TO_DEFAULT_ACTION.keys()) == set(EXPECTED_MONITORS)
    for monitor_id in EXPECTED_MONITORS:
        action = action_for_monitor(monitor_id)
        assert action is not None
        assert monitor_id in action.applicable_monitors
        assert action.action_id in ACTION_CATALOGUE
        assert action.preconditions
        assert action.verification_criteria
        assert action.limitations
        assert action.required_approver_roles


def test_unknown_action_and_monitor_handling() -> None:
    assert action_for_monitor("M99_DOES_NOT_EXIST") is None
    with pytest.raises(RemediationError, match="Unknown remediation action_id"):
        get_action("ACT_DOES_NOT_EXIST")


def test_risk_assessment_never_allows_auto_approval() -> None:
    for action in ACTION_CATALOGUE.values():
        for severity in ("LOW", "MEDIUM", "HIGH", "CRITICAL"):
            risk = assess_action_risk(action, severity)
            assert risk.auto_approval_allowed is False
            assert risk.required_authorization


def test_critical_anomaly_escalates_to_high_risk_and_senior_auth() -> None:
    m2_action = get_action("ACT_M2_AUDIT_QUANTITY_TRANSFORMATION")
    assert m2_action.risk_level == RiskLevel.MEDIUM
    escalated = assess_action_risk(m2_action, "CRITICAL")
    assert escalated.risk_level == RiskLevel.HIGH
    assert escalated.required_authorization == ["senior_data_engineer", "data_owner"]
    assert escalated.manual_investigation_preferred is True
    assert escalated.auto_approval_allowed is False


def test_m3_price_audit_is_high_risk_by_default() -> None:
    m3_action = get_action("ACT_M3_AUDIT_PRICE_SCALE_AND_PRECISION")
    risk = assess_action_risk(m3_action, "WARNING")
    assert risk.risk_level == RiskLevel.HIGH
    assert "data_engineer" not in risk.required_authorization
    assert risk.required_authorization == ["senior_data_engineer", "data_owner"]

"""Deterministic risk assessment for proposed remediation actions."""

from __future__ import annotations

from analytics.remediation.models import (
    RemediationAction,
    Reversibility,
    RiskAssessment,
    RiskLevel,
)


def assess_action_risk(action: RemediationAction, anomaly_severity: str) -> RiskAssessment:
    """Classify action risk conservatively; HIGH risk never permits auto-approval."""
    # Escalate MEDIUM to HIGH if underlying anomaly is CRITICAL/HIGH
    level = action.risk_level
    if anomaly_severity == "CRITICAL" and level != RiskLevel.HIGH:
        level = RiskLevel.HIGH

    if level == RiskLevel.HIGH:
        downstream = [
            f"Changes affecting {action.target_component} can impact downstream revenue, ASP, and mart KPIs.",
            "Requires isolated branch testing and senior authorization before any future execution.",
        ]
        integrity = "High data-integrity sensitivity; strict exact NUMERIC(14,3) verification required."
        auth = ["senior_data_engineer", "data_owner"]
        manual_pref = True
    elif level == RiskLevel.MEDIUM:
        downstream = [f"Indirect impact on analytical reviews consuming {action.target_component}."]
        integrity = "Moderate sensitivity; read-only audit preserves source integrity."
        auth = list(action.required_approver_roles)
        manual_pref = True
    else:
        downstream = ["Read-only inspection; zero mutation of pipeline tables or KPI outputs."]
        integrity = "Low data-integrity risk; source data remains immutable."
        auth = list(action.required_approver_roles)
        manual_pref = False

    return RiskAssessment(
        risk_level=level,
        downstream_effects=downstream,
        data_integrity_implications=integrity,
        required_authorization=auth,
        rollback_possible=action.reversibility != Reversibility.PARTIALLY_REVERSIBLE
        or level != RiskLevel.HIGH,
        manual_investigation_preferred=manual_pref,
        auto_approval_allowed=False,  # Explicit human approval required across Phase 14
    )

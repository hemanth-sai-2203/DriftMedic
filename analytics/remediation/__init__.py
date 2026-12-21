"""DriftMedic Phase 14 — Controlled Remediation and Action Management.

Offline, human-in-the-loop remediation recommendation, risk assessment, approval
state machine, and dry-run audit framework. Actual live execution is disabled.
"""

from analytics.remediation.catalogue import ACTION_CATALOGUE, get_action
from analytics.remediation.dry_run import execute_dry_run
from analytics.remediation.models import (
    ACTION_EXECUTION_ENABLED,
    REMEDIATION_ENGINE_VERSION,
    ActionStatus,
    ApprovalRecord,
    DryRunResult,
    Recommendation,
    RemediationAction,
    RemediationError,
    RemediationPlanReport,
    Reversibility,
    RiskAssessment,
    RiskLevel,
)
from analytics.remediation.recommender import RemediationRecommender
from analytics.remediation.workflow import apply_approval, transition_status

__all__ = [
    "ACTION_CATALOGUE",
    "ACTION_EXECUTION_ENABLED",
    "ActionStatus",
    "ApprovalRecord",
    "DryRunResult",
    "REMEDIATION_ENGINE_VERSION",
    "Recommendation",
    "RemediationAction",
    "RemediationError",
    "RemediationPlanReport",
    "RemediationRecommender",
    "Reversibility",
    "RiskAssessment",
    "RiskLevel",
    "apply_approval",
    "execute_dry_run",
    "get_action",
    "transition_status",
]

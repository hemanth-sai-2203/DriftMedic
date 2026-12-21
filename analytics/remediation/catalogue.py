"""Structured safe remediation action catalogue covering all five monitor families."""

from __future__ import annotations

from analytics.remediation.models import (
    RemediationAction,
    RemediationError,
    Reversibility,
    RiskLevel,
)

ACTION_CATALOGUE: dict[str, RemediationAction] = {
    "ACT_M1_INVESTIGATE_REVENUE_CONCENTRATION": RemediationAction(
        action_id="ACT_M1_INVESTIGATE_REVENUE_CONCENTRATION",
        applicable_monitors=("M1_INVOICE_REVENUE_DISTRIBUTION",),
        title="Manual review of top-revenue invoices and staging totals",
        description="Inspect top-1 and upper-quantile invoices in an isolated read-only snapshot to distinguish wholesale orders from price/duplication errors.",
        expected_outcome="Confirmed classification of revenue-concentration driver without modifying raw or mart tables.",
        preconditions=("Phase 12 M1 anomaly report available", "Phase 13 lineage chain verified"),
        risk_level=RiskLevel.LOW,
        required_approver_roles=("data_engineer", "senior_data_engineer", "data_owner"),
        reversibility=Reversibility.NON_MUTATING,
        verification_criteria=("Top invoices reconciled against raw source lines", "Read-only audit note recorded"),
        limitations="Does not automatically adjust or delete extreme wholesale invoices.",
        target_component="intermediate.int_online_retail_ii__invoice_metrics",
    ),
    "ACT_M2_AUDIT_QUANTITY_TRANSFORMATION": RemediationAction(
        action_id="ACT_M2_AUDIT_QUANTITY_TRANSFORMATION",
        applicable_monitors=("M2_QUANTITY_DISTRIBUTION",),
        title="Audit VALID_SALE quantity scaling and order-size outliers",
        description="Compare flagged VALID_SALE quantity quantiles against raw.online_retail_ii quantities to verify absence of unit multipliers.",
        expected_outcome="Verified whether quantity shift reflects legitimate bulk orders or transformation scaling.",
        preconditions=("Phase 12 M2 anomaly report available", "Raw baseline extract readable"),
        risk_level=RiskLevel.MEDIUM,
        required_approver_roles=("data_engineer", "senior_data_engineer", "data_owner"),
        reversibility=Reversibility.NON_MUTATING,
        verification_criteria=("Raw vs staged quantity ratio audited", "No silent rounding or truncation"),
        limitations="Cannot auto-rescale quantities without verified upstream unit contract.",
        target_component="staging.stg_online_retail_ii",
    ),
    "ACT_M3_AUDIT_PRICE_SCALE_AND_PRECISION": RemediationAction(
        action_id="ACT_M3_AUDIT_PRICE_SCALE_AND_PRECISION",
        applicable_monitors=("M3_UNIT_PRICE_DISTRIBUTION",),
        title="Audit unit-price scaling and NUMERIC(14,3) precision",
        description="Compare transformed unit prices against raw GBP prices on flagged periods to detect 100x/0.1x scaling defects or precision loss.",
        expected_outcome="Documented confirmation of price-scale integrity or isolated SQL patch proposal.",
        preconditions=("Phase 12 M3 anomaly report available", "Exact Decimal comparison enabled"),
        risk_level=RiskLevel.HIGH,
        required_approver_roles=("senior_data_engineer", "data_owner"),
        reversibility=Reversibility.PARTIALLY_REVERSIBLE,
        verification_criteria=("Raw vs transformed price ratio equals 1.000", "Zero malformed prices coerced to 0"),
        limitations="Live price rescaling is strictly disabled; requires isolated branch patch and human sign-off.",
        target_component="staging.stg_online_retail_ii",
    ),
    "ACT_M4_REVIEW_WEEKDAY_KPI_VARIANCE": RemediationAction(
        action_id="ACT_M4_REVIEW_WEEKDAY_KPI_VARIANCE",
        applicable_monitors=("M4_WEEKDAY_ROBUST_KPI",),
        title="Review weekday-aware KPI deviation against calendar and DQ checks",
        description="Cross-check flagged daily KPI variance against marts.dim_trading_calendar, promotions/seasonality, and Phase 11 deterministic DQ rules.",
        expected_outcome="Confirmed distinction between retail volatility, missing/shifted batch, or join/filter regression.",
        preconditions=("Target date is_full_day_comparable = true", "Phase 13 lineage report attached"),
        risk_level=RiskLevel.MEDIUM,
        required_approver_roles=("data_engineer", "senior_data_engineer", "data_owner"),
        reversibility=Reversibility.NON_MUTATING,
        verification_criteria=("Calendar closure flags verified", "Phase 11 reconciliation residual = 0"),
        limitations="Does not alter historical KPI values or invent missing trading days.",
        target_component="marts.fct_daily_retail_kpis",
    ),
    "ACT_M5_ESCALATE_CUSTOMER_ID_ATTRIBUTION": RemediationAction(
        action_id="ACT_M5_ESCALATE_CUSTOMER_ID_ATTRIBUTION",
        applicable_monitors=("M5_CUSTOMER_ID_NULL_RATE",),
        title="Escalate upstream Customer ID attribution check",
        description="Verify whether elevated canonical Customer ID NULL rate stems from normal seasonal guest checkouts or upstream attribution loss.",
        expected_outcome="Actionable upstream escalation ticket or documented seasonal-baseline confirmation.",
        preconditions=("Phase 12 M5 anomaly report available", "Baseline NULL rate (~22.76%) referenced"),
        risk_level=RiskLevel.MEDIUM,
        required_approver_roles=("data_engineer", "senior_data_engineer", "data_owner"),
        reversibility=Reversibility.NON_MUTATING,
        verification_criteria=("mixed_null_customer_invoice_count verified = 0", "Zero fabricated Customer IDs inserted"),
        limitations="Cannot backfill missing Customer IDs automatically.",
        target_component="raw.online_retail_ii",
    ),
}

MONITOR_TO_DEFAULT_ACTION: dict[str, str] = {
    "M1_INVOICE_REVENUE_DISTRIBUTION": "ACT_M1_INVESTIGATE_REVENUE_CONCENTRATION",
    "M2_QUANTITY_DISTRIBUTION": "ACT_M2_AUDIT_QUANTITY_TRANSFORMATION",
    "M3_UNIT_PRICE_DISTRIBUTION": "ACT_M3_AUDIT_PRICE_SCALE_AND_PRECISION",
    "M4_WEEKDAY_ROBUST_KPI": "ACT_M4_REVIEW_WEEKDAY_KPI_VARIANCE",
    "M5_CUSTOMER_ID_NULL_RATE": "ACT_M5_ESCALATE_CUSTOMER_ID_ATTRIBUTION",
}


def get_action(action_id: str) -> RemediationAction:
    if action_id not in ACTION_CATALOGUE:
        raise RemediationError(f"Unknown remediation action_id '{action_id}'.")
    return ACTION_CATALOGUE[action_id]


def action_for_monitor(monitor_id: str) -> RemediationAction | None:
    aid = MONITOR_TO_DEFAULT_ACTION.get(monitor_id)
    return ACTION_CATALOGUE[aid] if aid else None

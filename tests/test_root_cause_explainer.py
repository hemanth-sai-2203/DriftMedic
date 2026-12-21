"""Unit tests for deterministic Phase 13 explanations across M1–M5."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from analytics.root_cause.explainer import explain_anomaly
from analytics.root_cause.models import FindingCertainty


@pytest.mark.parametrize(
    ("monitor_id", "metric_name", "evidence"),
    [
        ("M1_INVOICE_REVENUE_DISTRIBUTION", "invoice_revenue_psi", {"observed_summary": {"max": 50000}, "baseline_summary": {"max": 5000}, "top1_invoice_share": 0.42}),
        ("M2_QUANTITY_DISTRIBUTION", "quantity_psi", {"observed_summary": {"median": 100}, "baseline_summary": {"median": 10}}),
        ("M3_UNIT_PRICE_DISTRIBUTION", "unit_price_psi", {"observed_summary": {"median": 250.0}, "baseline_summary": {"median": 2.5}, "excluded_malformed_prices": 0}),
        ("M4_WEEKDAY_ROBUST_KPI", "gross_merchandise_sales", {"weekday": 3, "history_sample_size": 70, "method": "mad_robust_z"}),
        ("M5_CUSTOMER_ID_NULL_RATE", "customer_id_null_rate", {"obs_nulls": 900, "obs_total": 1000, "base_nulls": 2276, "base_total": 10000}),
    ],
)
def test_explains_all_five_monitor_families_without_speculation(
    monitor_id: str, metric_name: str, evidence: dict
) -> None:
    anom = {
        "anomaly_id": f"a_{monitor_id}",
        "monitor_id": monitor_id,
        "metric_name": metric_name,
        "status": "ANOMALY",
        "severity": "HIGH",
        "observed_value": 1.25,
        "baseline_value": 0.0,
        "score": 1.25,
        "threshold": 0.25,
        "evidence": evidence,
    }
    mo = {"observation_period": "2011-10-12", "baseline_period": "2009-12-01..2011-06-30"}
    exp = explain_anomaly(anomaly=anom, monitor_obs=mo, index=1)

    assert exp.certainty_level == FindingCertainty.STATISTICALLY_SUPPORTED_EXPLANATION
    assert exp.evaluation_period == "2011-10-12"
    assert exp.baseline_period == "2009-12-01..2011-06-30"
    assert len(exp.directly_observed_evidence) >= 2
    assert len(exp.statistically_supported_explanations) >= 1
    assert len(exp.possible_contributing_factors) >= 1
    assert len(exp.unknown_or_unverified_causes) >= 1
    assert exp.lineage.target_monitor_id == monitor_id

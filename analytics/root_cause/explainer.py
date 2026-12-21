"""Deterministic, evidence-backed explainers for all five Phase 12 monitor families."""

from __future__ import annotations

from typing import Any

from analytics.root_cause.lineage import build_lineage_for_monitor
from analytics.root_cause.models import FindingCertainty, RootCauseExplanation


def explain_anomaly(
    *,
    anomaly: dict[str, Any],
    monitor_obs: dict[str, Any] | None,
    index: int,
) -> RootCauseExplanation:
    """Produce a deterministic, non-speculative explanation for one Phase 12 AnomalyResult."""
    mid = anomaly["monitor_id"]
    metric = anomaly["metric_name"]
    obs_val = anomaly.get("observed_value")
    base_val = anomaly.get("baseline_value")
    score = anomaly.get("score")
    threshold = anomaly.get("threshold")
    ev = anomaly.get("evidence", {}) or {}
    eval_period = (monitor_obs or {}).get("observation_period", "unknown")
    base_period = (monitor_obs or {}).get("baseline_period", "unknown")

    observed_evidence: list[dict[str, Any]] = [
        {
            "certainty": FindingCertainty.DIRECTLY_OBSERVED_EVIDENCE.value,
            "fact": f"Observed {metric}={obs_val}, baseline={base_val}, score={score}, threshold={threshold}.",
        }
    ]
    supported: list[str] = []
    possible: list[str] = []
    unknown: list[str] = [
        "Underlying upstream business or operational event cannot be confirmed from statistical metrics alone.",
        "Correlation with a statistical flag does not establish root cause without deterministic evidence or upstream inspection.",
    ]

    if mid == "M1_INVOICE_REVENUE_DISTRIBUTION":
        if "observed_summary" in ev:
            observed_evidence.append(
                {
                    "certainty": FindingCertainty.DIRECTLY_OBSERVED_EVIDENCE.value,
                    "fact": f"Observed invoice revenue summary={ev['observed_summary']}; baseline={ev.get('baseline_summary')}; top-1 share={ev.get('top1_invoice_share')}.",
                }
            )
        supported.append(f"Invoice-level revenue distribution diverged from {base_period} (PSI={score} >= {threshold}).")
        possible.extend([
            "Concentrated wholesale/bulk orders shifting upper revenue quantiles.",
            "Unit-price scaling changes or duplicated transaction lines inflating invoice totals.",
        ])
        summary = f"M1 flagged an invoice-revenue distribution shift (PSI={score}, threshold={threshold}) during {eval_period}."

    elif mid == "M2_QUANTITY_DISTRIBUTION":
        if "observed_summary" in ev:
            observed_evidence.append(
                {
                    "certainty": FindingCertainty.DIRECTLY_OBSERVED_EVIDENCE.value,
                    "fact": f"Observed VALID_SALE quantity summary={ev['observed_summary']}; baseline={ev.get('baseline_summary')}.",
                }
            )
        supported.append(f"VALID_SALE transaction-line quantity distribution shifted relative to {base_period} (PSI={score} >= {threshold}).")
        possible.extend([
            "Bulk wholesale order surge or seasonal stocking pattern.",
            "Upstream quantity-unit multiplier or compensating quantity/price transformation.",
        ])
        summary = f"M2 flagged a VALID_SALE quantity distribution shift (PSI={score}, threshold={threshold}) during {eval_period}."

    elif mid == "M3_UNIT_PRICE_DISTRIBUTION":
        if "observed_summary" in ev:
            observed_evidence.append(
                {
                    "certainty": FindingCertainty.DIRECTLY_OBSERVED_EVIDENCE.value,
                    "fact": f"Observed unit-price summary={ev['observed_summary']}; baseline={ev.get('baseline_summary')}; excluded_malformed={ev.get('excluded_malformed_prices', 0)}.",
                }
            )
        supported.append(f"VALID_SALE unit-price distribution shifted relative to {base_period} (PSI={score} >= {threshold}).")
        possible.extend([
            "Product-mix shift toward higher- or lower-priced merchandise.",
            "Unit-price currency/scale conversion error (e.g., pence vs. pounds) or compensating division.",
        ])
        summary = f"M3 flagged a VALID_SALE unit-price distribution shift (PSI={score}, threshold={threshold}) during {eval_period}."

    elif mid == "M4_WEEKDAY_ROBUST_KPI":
        if ev:
            observed_evidence.append(
                {
                    "certainty": FindingCertainty.DIRECTLY_OBSERVED_EVIDENCE.value,
                    "fact": f"Weekday={ev.get('weekday')}, history_sample_size={ev.get('history_sample_size')}, method={ev.get('method')}.",
                }
            )
        supported.append(f"Daily KPI '{metric}' deviated from causal weekday history ({base_period}) by robust z={score} (threshold |z| >= {threshold}).")
        possible.extend([
            "Genuine retail volatility, promotions, or Q4 seasonal demand spikes.",
            "Upstream missing/delayed batch, join fan-out, over-filtering, or event-date shift.",
        ])
        summary = f"M4 flagged weekday-aware KPI '{metric}' on {eval_period} (robust z={score}, threshold={threshold})."

    elif mid == "M5_CUSTOMER_ID_NULL_RATE":
        if ev:
            observed_evidence.append(
                {
                    "certainty": FindingCertainty.DIRECTLY_OBSERVED_EVIDENCE.value,
                    "fact": f"Observed NULLs={ev.get('obs_nulls')}/{ev.get('obs_total')}; baseline NULLs={ev.get('base_nulls')}/{ev.get('base_total')}.",
                }
            )
        supported.append(f"Canonical Customer ID NULL proportion shifted from {base_val} to {obs_val} (two-proportion z={score}, threshold |z| >= {threshold}).")
        possible.extend([
            "Known seasonal guest-checkout wave (historical monthly range ~14.6%-37.9%).",
            "Upstream customer-attribution lookup regression dropping populated identifiers.",
        ])
        summary = f"M5 flagged a canonical Customer ID NULL-rate shift ({base_val} -> {obs_val}, z={score}) during {eval_period}."

    else:
        supported.append(f"Monitor '{mid}' reported anomaly on '{metric}' with score={score}.")
        summary = f"Monitor '{mid}' flagged metric '{metric}' during {eval_period}."

    lineage = build_lineage_for_monitor(mid, metric)
    return RootCauseExplanation(
        explanation_id=f"exp_{index:03d}_{mid.lower()}_{metric}",
        anomaly_id=anomaly.get("anomaly_id"),
        monitor_id=mid,
        metric_name=metric,
        status=anomaly.get("status", "ANOMALY"),
        severity=anomaly.get("severity", "LOW"),
        observed_value=obs_val,
        baseline_value=base_val,
        score=score,
        threshold=threshold,
        evaluation_period=eval_period,
        baseline_period=base_period,
        summary=summary,
        directly_observed_evidence=observed_evidence,
        statistically_supported_explanations=supported,
        possible_contributing_factors=possible,
        unknown_or_unverified_causes=unknown,
        lineage=lineage,
        certainty_level=FindingCertainty.STATISTICALLY_SUPPORTED_EXPLANATION,
    )

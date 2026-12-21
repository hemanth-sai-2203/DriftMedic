"""Reproducible statistical threshold calibration without temporal leakage."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from analytics.anomaly_detection.baselines import (
    DEFAULT_EVAL_END,
    DEFAULT_EVAL_START,
    DEFAULT_TRAINING_END,
    DEFAULT_TRAINING_START,
    chronological_split,
)
from analytics.anomaly_detection.distributions import (
    build_quantile_bin_edges,
    summarize_distribution,
)
from analytics.anomaly_detection.models import CalibrationRecord
from analytics.anomaly_detection.preprocessing import extract_invoice_revenues
from analytics.fault_injection.baseline import BaselineBundle, to_decimal
from analytics.fault_injection.catalogue import canonical_sha256

CALIBRATION_VERSION = "1.0.0"
MIN_WEEKDAY_SAMPLE_SIZE = 10
MIN_DISTRIBUTION_SAMPLE_SIZE = 100
DEFAULT_ROBUST_Z_THRESHOLD = 3.5  # Iglewicz & Hoaglin standard threshold
DEFAULT_PSI_MODERATE = 0.10
DEFAULT_PSI_SIGNIFICANT = 0.25
DEFAULT_PROPORTION_Z_THRESHOLD = 3.5  # Conservative two-proportion z threshold


def calibrate_from_bundle(
    bundle: BaselineBundle,
    daily_series: list[dict[str, Any]],
    *,
    training_end: str = DEFAULT_TRAINING_END,
    eval_start: str = DEFAULT_EVAL_START,
    eval_end: str = DEFAULT_EVAL_END,
) -> dict[str, Any]:
    """Build deterministic calibration records strictly from dates <= training_end."""
    train_days, eval_days = chronological_split(
        daily_series,
        training_end=training_end,
        eval_start=eval_start,
        eval_end=eval_end,
    )
    train_dates = {d["date_day"] for d in train_days}
    train_period = f"{DEFAULT_TRAINING_START}..{training_end}"
    eval_period = f"{eval_start}..{eval_end}"

    train_valid_sales = [
        r
        for r in bundle.canonical_rows
        if r["_record_class"] == "VALID_SALE" and r["_event_date"] in train_dates
    ]

    # Monitor 1: Invoice revenue distribution
    inv_revs = [float(v) for v in extract_invoice_revenues(train_valid_sales).values()]
    inv_total = sum(inv_revs)
    top1_share = (max(inv_revs) / inv_total) if (inv_revs and inv_total > 0) else 0.0
    m1_edges = build_quantile_bin_edges(inv_revs, num_bins=10)

    # Monitor 2: Quantity distribution (VALID_SALE only)
    qtys = [float(r["Quantity"]) for r in train_valid_sales if isinstance(r.get("Quantity"), int)]
    m2_edges = build_quantile_bin_edges(qtys, num_bins=10)

    # Monitor 3: Unit-price distribution (VALID_SALE only)
    prices = [float(to_decimal(r["Price"])) for r in train_valid_sales if to_decimal(r.get("Price")) is not None]
    m3_edges = build_quantile_bin_edges(prices, num_bins=10)

    # Monitor 5: Canonical Customer ID NULL proportion over training comparable days
    train_null_cust = sum(d["null_customer_id_count"] for d in train_days)
    train_staged_total = sum(d["staged_record_count"] for d in train_days)
    train_null_rate = (train_null_cust / train_staged_total) if train_staged_total > 0 else 0.0

    # Build weekday counts in training period for documentation
    weekday_counts: dict[str, int] = {}
    for d in train_days:
        wk = str(d["weekday"])
        weekday_counts[wk] = weekday_counts.get(wk, 0) + 1

    records_raw: list[dict[str, Any]] = [
        {
            "calibration_id": f"cal_m1_v{CALIBRATION_VERSION}",
            "monitor_id": "M1_INVOICE_REVENUE_DISTRIBUTION",
            "training_period": train_period,
            "calibration_period": train_period,
            "sample_size": len(inv_revs),
            "method": "empirical_quantiles_and_psi",
            "parameters": {"bin_edges": m1_edges, "summary": summarize_distribution(inv_revs), "top1_share_baseline": round(top1_share, 6), "epsilon": 1e-6},
            "thresholds": {"psi_moderate": DEFAULT_PSI_MODERATE, "psi_significant": DEFAULT_PSI_SIGNIFICANT, "top1_share_alert": round(max(0.10, top1_share * 2.0), 6)},
            "minimum_sample_size": MIN_DISTRIBUTION_SAMPLE_SIZE,
            "fallback_method": "INSUFFICIENT_DATA",
        },
        {
            "calibration_id": f"cal_m2_v{CALIBRATION_VERSION}",
            "monitor_id": "M2_QUANTITY_DISTRIBUTION",
            "training_period": train_period,
            "calibration_period": train_period,
            "sample_size": len(qtys),
            "method": "empirical_quantiles_and_psi",
            "parameters": {"bin_edges": m2_edges, "summary": summarize_distribution(qtys), "epsilon": 1e-6},
            "thresholds": {"psi_moderate": DEFAULT_PSI_MODERATE, "psi_significant": DEFAULT_PSI_SIGNIFICANT},
            "minimum_sample_size": MIN_DISTRIBUTION_SAMPLE_SIZE,
            "fallback_method": "INSUFFICIENT_DATA",
        },
        {
            "calibration_id": f"cal_m3_v{CALIBRATION_VERSION}",
            "monitor_id": "M3_UNIT_PRICE_DISTRIBUTION",
            "training_period": train_period,
            "calibration_period": train_period,
            "sample_size": len(prices),
            "method": "empirical_quantiles_and_psi",
            "parameters": {"bin_edges": m3_edges, "summary": summarize_distribution(prices), "epsilon": 1e-6},
            "thresholds": {"psi_moderate": DEFAULT_PSI_MODERATE, "psi_significant": DEFAULT_PSI_SIGNIFICANT},
            "minimum_sample_size": MIN_DISTRIBUTION_SAMPLE_SIZE,
            "fallback_method": "INSUFFICIENT_DATA",
        },
        {
            "calibration_id": f"cal_m4_v{CALIBRATION_VERSION}",
            "monitor_id": "M4_WEEKDAY_ROBUST_KPI",
            "training_period": train_period,
            "calibration_period": train_period,
            "sample_size": len(train_days),
            "method": "weekday_median_mad_robust_z",
            "parameters": {"weekday_sample_counts": weekday_counts, "mad_scale": 0.67448975, "multiple_comparisons_note": "Bonferroni-aware evaluation across 7 daily KPIs documented; robust z >= 3.5 flagged as ANOMALY."},
            "thresholds": {"robust_z_abs": DEFAULT_ROBUST_Z_THRESHOLD, "robust_z_high": 5.0},
            "minimum_sample_size": MIN_WEEKDAY_SAMPLE_SIZE,
            "fallback_method": "iqr_fallback_z_or_INSUFFICIENT_DATA",
        },
        {
            "calibration_id": f"cal_m5_v{CALIBRATION_VERSION}",
            "monitor_id": "M5_CUSTOMER_ID_NULL_RATE",
            "training_period": train_period,
            "calibration_period": train_period,
            "sample_size": train_staged_total,
            "method": "two_proportion_z_test",
            "parameters": {"baseline_nulls": train_null_cust, "baseline_total": train_staged_total, "baseline_null_rate": round(train_null_rate, 6)},
            "thresholds": {"abs_z_threshold": DEFAULT_PROPORTION_Z_THRESHOLD, "high_abs_z_threshold": 5.0},
            "minimum_sample_size": MIN_DISTRIBUTION_SAMPLE_SIZE,
            "fallback_method": "INSUFFICIENT_DATA",
        },
    ]

    cal_records = [
        CalibrationRecord(**rec, calibration_fingerprint=canonical_sha256(rec)).to_dict()
        for rec in records_raw
    ]
    overall_fp = canonical_sha256(
        {
            "version": CALIBRATION_VERSION,
            "training_period": train_period,
            "records": [r["calibration_fingerprint"] for r in cal_records],
        }
    )

    return {
        "calibration_version": CALIBRATION_VERSION,
        "training_period": train_period,
        "evaluation_period": eval_period,
        "training_comparable_days": len(train_days),
        "evaluation_comparable_days": len(eval_days),
        "calibration_fingerprint": overall_fp,
        "records": cal_records,
    }


def save_calibration(calibration: dict[str, Any], path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(calibration, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path.resolve()


def load_calibration(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))

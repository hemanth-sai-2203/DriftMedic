"""Five approved statistical monitor families (M1–M5), zero ground-truth leakage."""

from __future__ import annotations

from typing import Any

from analytics.anomaly_detection.baselines import causal_weekday_history
from analytics.anomaly_detection.calibration import (
    DEFAULT_PROPORTION_Z_THRESHOLD,
    DEFAULT_PSI_SIGNIFICANT,
    DEFAULT_ROBUST_Z_THRESHOLD,
    MIN_DISTRIBUTION_SAMPLE_SIZE,
    MIN_WEEKDAY_SAMPLE_SIZE,
)
from analytics.anomaly_detection.distributions import (
    median,
    population_stability_index,
    robust_z_score,
    summarize_distribution,
    two_proportion_z_stat,
)
from analytics.anomaly_detection.models import (
    AnomalyResult,
    AnomalyStatus,
    MonitorObservation,
    Severity,
)
from analytics.anomaly_detection.preprocessing import extract_invoice_revenues
from analytics.fault_injection.baseline import to_decimal

KPI_KEYS: tuple[str, ...] = (
    "gross_merchandise_sales",
    "net_merchandise_sales",
    "invoice_count",
    "transaction_line_count",
    "gross_quantity_sold",
    "average_invoice_value",
    "average_selling_price",
)


def _severity_from_z(abs_z: float) -> Severity:
    if abs_z >= 8.0:
        return Severity.HIGH
    if abs_z >= 5.0:
        return Severity.MEDIUM
    return Severity.LOW


def _severity_from_psi(psi: float) -> Severity:
    if psi >= 0.50:
        return Severity.HIGH
    if psi >= DEFAULT_PSI_SIGNIFICANT:
        return Severity.MEDIUM
    return Severity.LOW


def evaluate_distribution_monitors(
    *,
    evaluation_id: str,
    baseline_sales: list[dict[str, Any]],
    observed_sales: list[dict[str, Any]],
    observation_period: str,
    baseline_period: str,
    excluded_malformed_price_count: int = 0,
) -> tuple[list[MonitorObservation], list[AnomalyResult]]:
    """Run M1 (Invoice Revenue), M2 (Quantity), and M3 (Unit Price) monitors."""
    obs: list[MonitorObservation] = []
    anomalies: list[AnomalyResult] = []

    # M1 — Invoice revenue distribution & top-1 share
    base_inv = [float(v) for v in extract_invoice_revenues(baseline_sales).values()]
    cur_inv = [float(v) for v in extract_invoice_revenues(observed_sales).values()]
    if len(base_inv) < MIN_DISTRIBUTION_SAMPLE_SIZE or len(cur_inv) < 10:
        obs.append(
            MonitorObservation(
                "M1_INVOICE_REVENUE_DISTRIBUTION", "Invoice revenue distribution", "M1_INVOICE_REVENUE_DISTRIBUTION",
                "invoice_revenue_psi", None, None, None, None, "psi", DEFAULT_PSI_SIGNIFICANT, "psi",
                observation_period, baseline_period, len(cur_inv), MIN_DISTRIBUTION_SAMPLE_SIZE, AnomalyStatus.INSUFFICIENT_DATA,
            )
        )
    else:
        psi_m1 = population_stability_index(base_inv, cur_inv)
        assert psi_m1 is not None
        base_sum = summarize_distribution(base_inv)
        cur_sum = summarize_distribution(cur_inv)
        cur_top1 = (max(cur_inv) / sum(cur_inv)) if sum(cur_inv) > 0 else 0.0
        st = AnomalyStatus.ANOMALY if psi_m1 >= DEFAULT_PSI_SIGNIFICANT else AnomalyStatus.NORMAL
        obs.append(
            MonitorObservation(
                "M1_INVOICE_REVENUE_DISTRIBUTION", "Invoice revenue distribution", "M1_INVOICE_REVENUE_DISTRIBUTION",
                "invoice_revenue_psi", round(psi_m1, 6), 0.0, round(psi_m1, 6), round(psi_m1, 6), "psi",
                DEFAULT_PSI_SIGNIFICANT, "psi", observation_period, baseline_period, len(cur_inv),
                MIN_DISTRIBUTION_SAMPLE_SIZE, st,
            )
        )
        if st == AnomalyStatus.ANOMALY:
            anomalies.append(
                AnomalyResult(
                    f"anom_{evaluation_id}_m1", evaluation_id, "M1_INVOICE_REVENUE_DISTRIBUTION",
                    "invoice_revenue_psi", st, _severity_from_psi(psi_m1), round(psi_m1, 6), 0.0,
                    round(psi_m1, 6), round(psi_m1, 6), DEFAULT_PSI_SIGNIFICANT,
                    {"baseline_summary": base_sum, "observed_summary": cur_sum, "top1_invoice_share": round(cur_top1, 6)},
                    f"Invoice revenue distribution shifted significantly (PSI={psi_m1:.4f} >= {DEFAULT_PSI_SIGNIFICANT}).",
                    "Statistical anomaly indicates unusual invoice-revenue distribution, not confirmed root cause.",
                )
            )

    # M2 — Quantity distribution (VALID_SALE only)
    base_qty = [float(r["Quantity"]) for r in baseline_sales if isinstance(r.get("Quantity"), int)]
    cur_qty = [float(r["Quantity"]) for r in observed_sales if isinstance(r.get("Quantity"), int)]
    if len(base_qty) < MIN_DISTRIBUTION_SAMPLE_SIZE or len(cur_qty) < 10:
        obs.append(
            MonitorObservation(
                "M2_QUANTITY_DISTRIBUTION", "Quantity distribution", "M2_QUANTITY_DISTRIBUTION",
                "quantity_psi", None, None, None, None, "psi", DEFAULT_PSI_SIGNIFICANT, "psi",
                observation_period, baseline_period, len(cur_qty), MIN_DISTRIBUTION_SAMPLE_SIZE, AnomalyStatus.INSUFFICIENT_DATA,
            )
        )
    else:
        psi_m2 = population_stability_index(base_qty, cur_qty)
        assert psi_m2 is not None
        st = AnomalyStatus.ANOMALY if psi_m2 >= DEFAULT_PSI_SIGNIFICANT else AnomalyStatus.NORMAL
        obs.append(
            MonitorObservation(
                "M2_QUANTITY_DISTRIBUTION", "Quantity distribution", "M2_QUANTITY_DISTRIBUTION",
                "quantity_psi", round(psi_m2, 6), 0.0, round(psi_m2, 6), round(psi_m2, 6), "psi",
                DEFAULT_PSI_SIGNIFICANT, "psi", observation_period, baseline_period, len(cur_qty),
                MIN_DISTRIBUTION_SAMPLE_SIZE, st,
            )
        )
        if st == AnomalyStatus.ANOMALY:
            anomalies.append(
                AnomalyResult(
                    f"anom_{evaluation_id}_m2", evaluation_id, "M2_QUANTITY_DISTRIBUTION",
                    "quantity_psi", st, _severity_from_psi(psi_m2), round(psi_m2, 6), 0.0,
                    round(psi_m2, 6), round(psi_m2, 6), DEFAULT_PSI_SIGNIFICANT,
                    {"baseline_summary": summarize_distribution(base_qty), "observed_summary": summarize_distribution(cur_qty)},
                    f"VALID_SALE quantity distribution shifted significantly (PSI={psi_m2:.4f} >= {DEFAULT_PSI_SIGNIFICANT}).",
                    "Reflects distribution shift only; legitimate bulk wholesale orders can produce shifts.",
                )
            )

    # M3 — Unit-price distribution (VALID_SALE only)
    base_price = [float(to_decimal(r["Price"])) for r in baseline_sales if to_decimal(r.get("Price")) is not None]
    cur_price: list[float] = []
    malformed = excluded_malformed_price_count
    for r in observed_sales:
        try:
            d = to_decimal(r.get("Price"))
            if d is not None:
                cur_price.append(float(d))
        except Exception:
            malformed += 1

    if len(base_price) < MIN_DISTRIBUTION_SAMPLE_SIZE or len(cur_price) < 10:
        obs.append(
            MonitorObservation(
                "M3_UNIT_PRICE_DISTRIBUTION", "Unit-price distribution", "M3_UNIT_PRICE_DISTRIBUTION",
                "unit_price_psi", None, None, None, None, "psi", DEFAULT_PSI_SIGNIFICANT, "psi",
                observation_period, baseline_period, len(cur_price), MIN_DISTRIBUTION_SAMPLE_SIZE, AnomalyStatus.INSUFFICIENT_DATA,
            )
        )
    else:
        psi_m3 = population_stability_index(base_price, cur_price)
        assert psi_m3 is not None
        st = AnomalyStatus.ANOMALY if psi_m3 >= DEFAULT_PSI_SIGNIFICANT else AnomalyStatus.NORMAL
        obs.append(
            MonitorObservation(
                "M3_UNIT_PRICE_DISTRIBUTION", "Unit-price distribution", "M3_UNIT_PRICE_DISTRIBUTION",
                "unit_price_psi", round(psi_m3, 6), 0.0, round(psi_m3, 6), round(psi_m3, 6), "psi",
                DEFAULT_PSI_SIGNIFICANT, "psi", observation_period, baseline_period, len(cur_price),
                MIN_DISTRIBUTION_SAMPLE_SIZE, st,
            )
        )
        if st == AnomalyStatus.ANOMALY:
            anomalies.append(
                AnomalyResult(
                    f"anom_{evaluation_id}_m3", evaluation_id, "M3_UNIT_PRICE_DISTRIBUTION",
                    "unit_price_psi", st, _severity_from_psi(psi_m3), round(psi_m3, 6), 0.0,
                    round(psi_m3, 6), round(psi_m3, 6), DEFAULT_PSI_SIGNIFICANT,
                    {
                        "baseline_summary": summarize_distribution(base_price),
                        "observed_summary": summarize_distribution(cur_price),
                        "excluded_malformed_prices": malformed,
                    },
                    f"VALID_SALE unit-price distribution shifted significantly (PSI={psi_m3:.4f} >= {DEFAULT_PSI_SIGNIFICANT}).",
                    "Statistical shift in prices does not independently prove scaling corruption.",
                )
            )

    return obs, anomalies


def evaluate_weekday_kpi_monitor(
    *,
    evaluation_id: str,
    daily_series: list[dict[str, Any]],
    target_day: dict[str, Any],
    z_threshold: float = DEFAULT_ROBUST_Z_THRESHOLD,
) -> tuple[list[MonitorObservation], list[AnomalyResult]]:
    """Run M4 weekday-aware Median/MAD robust z-score monitor strictly causally."""
    obs: list[MonitorObservation] = []
    anomalies: list[AnomalyResult] = []
    ds = target_day["date_day"]

    if not target_day.get("is_full_day_comparable") or target_day.get("kpis") is None:
        obs.append(
            MonitorObservation(
                "M4_WEEKDAY_ROBUST_KPI", "Weekday-aware robust KPI deviation", "M4_WEEKDAY_ROBUST_KPI",
                "daily_kpis", None, None, None, None, "mad_robust_z", z_threshold, "z",
                ds, f"<{ds}", 0, MIN_WEEKDAY_SAMPLE_SIZE, AnomalyStatus.NOT_APPLICABLE,
            )
        )
        return obs, anomalies

    history = causal_weekday_history(daily_series, target_date=ds, target_weekday=target_day["weekday"])
    if len(history) < MIN_WEEKDAY_SAMPLE_SIZE:
        obs.append(
            MonitorObservation(
                "M4_WEEKDAY_ROBUST_KPI", "Weekday-aware robust KPI deviation", "M4_WEEKDAY_ROBUST_KPI",
                "daily_kpis", None, None, None, None, "mad_robust_z", z_threshold, "z",
                ds, f"weekday={target_day['weekday']} <{ds}", len(history), MIN_WEEKDAY_SAMPLE_SIZE,
                AnomalyStatus.INSUFFICIENT_DATA,
            )
        )
        return obs, anomalies

    for kpi in KPI_KEYS:
        obs_val = target_day["kpis"].get(kpi)
        base_vals = [float(h["kpis"][kpi]) for h in history if h["kpis"].get(kpi) is not None]
        if obs_val is None or len(base_vals) < MIN_WEEKDAY_SAMPLE_SIZE:
            obs.append(
                MonitorObservation(
                    "M4_WEEKDAY_ROBUST_KPI", f"Weekday robust {kpi}", "M4_WEEKDAY_ROBUST_KPI",
                    kpi, obs_val, None, None, None, "mad_robust_z", z_threshold, "z",
                    ds, f"weekday={target_day['weekday']} <{ds}", len(base_vals), MIN_WEEKDAY_SAMPLE_SIZE,
                    AnomalyStatus.INSUFFICIENT_DATA,
                )
            )
            continue

        z_val, method_used = robust_z_score(float(obs_val), base_vals)
        med = median(base_vals)
        assert med is not None
        if z_val is None:
            obs.append(
                MonitorObservation(
                    "M4_WEEKDAY_ROBUST_KPI", f"Weekday robust {kpi}", "M4_WEEKDAY_ROBUST_KPI",
                    kpi, round(float(obs_val), 4), round(med, 4), round(float(obs_val) - med, 4), None,
                    method_used, z_threshold, "z", ds, f"weekday={target_day['weekday']} <{ds}",
                    len(base_vals), MIN_WEEKDAY_SAMPLE_SIZE, AnomalyStatus.INSUFFICIENT_DATA,
                )
            )
            continue

        st = AnomalyStatus.ANOMALY if abs(z_val) >= z_threshold else AnomalyStatus.NORMAL
        obs.append(
            MonitorObservation(
                "M4_WEEKDAY_ROBUST_KPI", f"Weekday robust {kpi}", "M4_WEEKDAY_ROBUST_KPI",
                kpi, round(float(obs_val), 4), round(med, 4), round(float(obs_val) - med, 4),
                round(z_val, 4), method_used, z_threshold, "z", ds,
                f"weekday={target_day['weekday']} <{ds}", len(base_vals), MIN_WEEKDAY_SAMPLE_SIZE, st,
            )
        )
        if st == AnomalyStatus.ANOMALY:
            anomalies.append(
                AnomalyResult(
                    f"anom_{evaluation_id}_m4_{ds}_{kpi}", evaluation_id, "M4_WEEKDAY_ROBUST_KPI",
                    kpi, st, _severity_from_z(abs(z_val)), round(float(obs_val), 4), round(med, 4),
                    round(float(obs_val) - med, 4), round(z_val, 4), z_threshold,
                    {"weekday": target_day["weekday"], "history_sample_size": len(base_vals), "method": method_used},
                    f"Daily KPI '{kpi}' on {ds} deviated by robust z={z_val:.2f} (threshold |z| >= {z_threshold}).",
                    "Robust z-score is not a calibrated probability; seasonal/holiday spikes may trigger alerts.",
                )
            )

    return obs, anomalies


def evaluate_customer_null_rate_monitor(
    *,
    evaluation_id: str,
    obs_nulls: int,
    obs_total: int,
    base_nulls: int,
    base_total: int,
    observation_period: str,
    baseline_period: str,
    z_threshold: float = DEFAULT_PROPORTION_Z_THRESHOLD,
) -> tuple[MonitorObservation, AnomalyResult | None]:
    """Run M5 canonical Customer ID NULL-rate two-proportion z-test monitor."""
    if obs_total < 50 or base_total < MIN_DISTRIBUTION_SAMPLE_SIZE:
        return (
            MonitorObservation(
                "M5_CUSTOMER_ID_NULL_RATE", "Canonical Customer ID NULL rate", "M5_CUSTOMER_ID_NULL_RATE",
                "customer_id_null_rate", None, None, None, None, "two_proportion_z", z_threshold,
                "proportion", observation_period, baseline_period, obs_total, MIN_DISTRIBUTION_SAMPLE_SIZE,
                AnomalyStatus.INSUFFICIENT_DATA,
            ),
            None,
        )

    p_obs = obs_nulls / obs_total
    p_base = base_nulls / base_total
    z = two_proportion_z_stat(obs_nulls, obs_total, base_nulls, base_total)
    if z is None:
        return (
            MonitorObservation(
                "M5_CUSTOMER_ID_NULL_RATE", "Canonical Customer ID NULL rate", "M5_CUSTOMER_ID_NULL_RATE",
                "customer_id_null_rate", round(p_obs, 6), round(p_base, 6), round(p_obs - p_base, 6), None,
                "two_proportion_z", z_threshold, "proportion", observation_period, baseline_period,
                obs_total, MIN_DISTRIBUTION_SAMPLE_SIZE, AnomalyStatus.INSUFFICIENT_DATA,
            ),
            None,
        )

    st = AnomalyStatus.ANOMALY if abs(z) >= z_threshold else AnomalyStatus.NORMAL
    mo = MonitorObservation(
        "M5_CUSTOMER_ID_NULL_RATE", "Canonical Customer ID NULL rate", "M5_CUSTOMER_ID_NULL_RATE",
        "customer_id_null_rate", round(p_obs, 6), round(p_base, 6), round(p_obs - p_base, 6),
        round(z, 4), "two_proportion_z", z_threshold, "proportion", observation_period, baseline_period,
        obs_total, MIN_DISTRIBUTION_SAMPLE_SIZE, st,
    )
    anom = None
    if st == AnomalyStatus.ANOMALY:
        anom = AnomalyResult(
            f"anom_{evaluation_id}_m5_{observation_period}", evaluation_id, "M5_CUSTOMER_ID_NULL_RATE",
            "customer_id_null_rate", st, _severity_from_z(abs(z)), round(p_obs, 6), round(p_base, 6),
            round(p_obs - p_base, 6), round(z, 4), z_threshold,
            {"obs_nulls": obs_nulls, "obs_total": obs_total, "base_nulls": base_nulls, "base_total": base_total},
            f"Canonical Customer ID NULL rate ({p_obs:.4f}) shifted vs baseline ({p_base:.4f}), z={z:.2f}.",
            "Normal seasonal missingness waves (14.6%-37.9%) can exceed static z thresholds without indicating corruption.",
        )
    return mo, anom

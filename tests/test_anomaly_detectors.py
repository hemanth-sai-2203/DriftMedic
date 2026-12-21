"""Unit tests for all five statistical monitor families (M1–M5)."""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from analytics.anomaly_detection.detectors import (
    evaluate_customer_null_rate_monitor,
    evaluate_distribution_monitors,
)
from analytics.anomaly_detection.models import AnomalyStatus


def _make_sales(count: int, qty: int, price: str) -> list[dict]:
    return [
        {
            "_invoice_normalized": f"{500000 + i}",
            "Quantity": qty + (i % 5),
            "Price": price,
        }
        for i in range(count)
    ]


def test_distribution_monitors_detect_scale_shift_and_small_sample() -> None:
    base = _make_sales(200, 10, "2.50")
    normal_obs = _make_sales(100, 10, "2.50")
    obs_n, anoms_n = evaluate_distribution_monitors(
        evaluation_id="ev_n",
        baseline_sales=base,
        observed_sales=normal_obs,
        observation_period="p1",
        baseline_period="p0",
    )
    assert all(m.status == AnomalyStatus.NORMAL for m in obs_n)
    assert not anoms_n

    scaled_obs = _make_sales(100, 100, "250.00")
    obs_s, anoms_s = evaluate_distribution_monitors(
        evaluation_id="ev_s",
        baseline_sales=base,
        observed_sales=scaled_obs,
        observation_period="p1",
        baseline_period="p0",
    )
    assert any(m.status == AnomalyStatus.ANOMALY for m in obs_s)
    assert len(anoms_s) == 3

    tiny_obs, _ = evaluate_distribution_monitors(
        evaluation_id="ev_t",
        baseline_sales=base,
        observed_sales=_make_sales(5, 1, "1.00"),
        observation_period="p1",
        baseline_period="p0",
    )
    assert all(m.status == AnomalyStatus.INSUFFICIENT_DATA for m in tiny_obs)


def test_customer_null_rate_monitor() -> None:
    m_norm, a_norm = evaluate_customer_null_rate_monitor(
        evaluation_id="e1", obs_nulls=228, obs_total=1000, base_nulls=2276, base_total=10000,
        observation_period="d1", baseline_period="base",
    )
    assert m_norm.status == AnomalyStatus.NORMAL and a_norm is None

    m_anom, a_anom = evaluate_customer_null_rate_monitor(
        evaluation_id="e2", obs_nulls=950, obs_total=1000, base_nulls=2276, base_total=10000,
        observation_period="d1", baseline_period="base",
    )
    assert m_anom.status == AnomalyStatus.ANOMALY and a_anom is not None

    m_small, _ = evaluate_customer_null_rate_monitor(
        evaluation_id="e3", obs_nulls=1, obs_total=10, base_nulls=2276, base_total=10000,
        observation_period="d1", baseline_period="base",
    )
    assert m_small.status == AnomalyStatus.INSUFFICIENT_DATA

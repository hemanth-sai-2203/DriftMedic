"""Unit tests for Phase 12 statistical primitives and typed models."""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from analytics.anomaly_detection.distributions import (
    iqr,
    mad,
    median,
    population_stability_index,
    quantile,
    robust_z_score,
    two_proportion_z_stat,
)
from analytics.anomaly_detection.models import APPROVED_MONITOR_FAMILIES, AnomalyStatus


def test_five_approved_monitor_families_declared() -> None:
    ids = [m[0] for m in APPROVED_MONITOR_FAMILIES]
    assert ids == [
        "M1_INVOICE_REVENUE_DISTRIBUTION",
        "M2_QUANTITY_DISTRIBUTION",
        "M3_UNIT_PRICE_DISTRIBUTION",
        "M4_WEEKDAY_ROBUST_KPI",
        "M5_CUSTOMER_ID_NULL_RATE",
    ]


def test_statistical_primitives_and_stability() -> None:
    vals = [1.0, 2.0, 3.0, 4.0, 5.0]
    assert median(vals) == 3.0
    assert mad(vals) == 1.0
    assert quantile(vals, 0.5) == 3.0
    assert iqr(vals) == 2.0

    z, method = robust_z_score(10.0, vals)
    assert method == "mad_robust_z"
    assert z is not None and z > 4.0

    # Zero-MAD falls back cleanly to IQR or constant match
    z_const, m_const = robust_z_score(5.0, [5.0, 5.0, 5.0, 5.0])
    assert z_const == 0.0 and m_const == "constant_baseline_match"

    # PSI is 0 on identical distributions and positive on shifted distributions (handles zero bins)
    base = [float(i) for i in range(1, 101)]
    assert population_stability_index(base, base) == 0.0
    shifted = [float(i) * 10.0 for i in range(1, 101)]
    psi_shift = population_stability_index(base, shifted)
    assert psi_shift is not None and psi_shift > 0.25

    # Two-proportion z is 0 for equal rates and large for jumped NULL rate
    assert two_proportion_z_stat(200, 1000, 200, 1000) == 0.0
    z_jump = two_proportion_z_stat(900, 1000, 227, 1000)
    assert z_jump is not None and z_jump > 10.0
    assert AnomalyStatus.INSUFFICIENT_DATA.value == "INSUFFICIENT_DATA"

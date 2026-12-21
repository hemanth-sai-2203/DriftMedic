"""Explainable statistical primitives: quantiles, median/MAD, robust z, and PSI."""

from __future__ import annotations

import math
from typing import Sequence

# Consistency factor mapping MAD to normal-equivalent sigma: 1 / Phi^-1(0.75)
MAD_SCALE = 0.6744897501960817
DEFAULT_PSI_EPSILON = 1e-6


def median(values: Sequence[float]) -> float | None:
    if not values:
        return None
    s = sorted(values)
    n = len(s)
    mid = n // 2
    if n % 2 == 1:
        return float(s[mid])
    return float((s[mid - 1] + s[mid]) / 2.0)


def quantile(values: Sequence[float], q: float) -> float | None:
    """Linear-interpolation empirical quantile for q in [0, 1]."""
    if not values:
        return None
    if not 0.0 <= q <= 1.0:
        raise ValueError(f"Quantile q must be in [0, 1], got {q}.")
    s = sorted(values)
    n = len(s)
    if n == 1:
        return float(s[0])
    pos = q * (n - 1)
    lo = math.floor(pos)
    hi = math.ceil(pos)
    if lo == hi:
        return float(s[lo])
    frac = pos - lo
    return float(s[lo] + frac * (s[hi] - s[lo]))


def mad(values: Sequence[float]) -> float | None:
    """Median Absolute Deviation around the median."""
    if not values:
        return None
    med = median(values)
    assert med is not None
    abs_devs = [abs(x - med) for x in values]
    return median(abs_devs)


def iqr(values: Sequence[float]) -> float | None:
    if not values:
        return None
    q75 = quantile(values, 0.75)
    q25 = quantile(values, 0.25)
    assert q75 is not None and q25 is not None
    return float(q75 - q25)


def robust_z_score(observed: float, baseline: Sequence[float]) -> tuple[float | None, str]:
    """Compute robust standardized deviation with documented IQR fallback when MAD == 0."""
    if not baseline:
        return None, "empty_baseline"
    med = median(baseline)
    m = mad(baseline)
    assert med is not None and m is not None
    if m > 0.0:
        return float(MAD_SCALE * (observed - med) / m), "mad_robust_z"
    spread = iqr(baseline)
    if spread is not None and spread > 0.0:
        return float((observed - med) / (spread / 1.3489795003921634)), "iqr_fallback_z"
    if observed == med:
        return 0.0, "constant_baseline_match"
    return None, "degenerate_zero_spread_baseline"


def build_quantile_bin_edges(values: Sequence[float], num_bins: int = 10) -> list[float]:
    """Build strictly increasing internal bin edges from baseline empirical quantiles."""
    if len(values) < 2:
        return []
    edges: list[float] = []
    for i in range(1, num_bins):
        e = quantile(values, i / num_bins)
        assert e is not None
        if not edges or e > edges[-1]:
            edges.append(e)
    return edges


def bin_frequencies(values: Sequence[float], internal_edges: Sequence[float]) -> list[int]:
    """Assign values into len(internal_edges) + 1 histogram bins."""
    counts = [0] * (len(internal_edges) + 1)
    for v in values:
        idx = 0
        for edge in internal_edges:
            if v <= edge:
                break
            idx += 1
        counts[idx] += 1
    return counts


def population_stability_index(
    baseline_values: Sequence[float],
    observed_values: Sequence[float],
    *,
    internal_edges: Sequence[float] | None = None,
    epsilon: float = DEFAULT_PSI_EPSILON,
) -> float | None:
    """Compute numerically stable PSI with epsilon smoothing for zero-frequency bins."""
    if not baseline_values or not observed_values:
        return None
    edges = list(internal_edges) if internal_edges is not None else build_quantile_bin_edges(baseline_values)
    b_counts = bin_frequencies(baseline_values, edges)
    o_counts = bin_frequencies(observed_values, edges)

    b_total = float(len(baseline_values))
    o_total = float(len(observed_values))
    psi = 0.0
    for bc, oc in zip(b_counts, o_counts):
        bp = max(bc / b_total, epsilon)
        op = max(oc / o_total, epsilon)
        psi += (op - bp) * math.log(op / bp)
    return float(max(0.0, psi))


def two_proportion_z_stat(
    obs_nulls: int,
    obs_total: int,
    base_nulls: int,
    base_total: int,
) -> float | None:
    """Compute two-proportion z-statistic for missingness rate shifts."""
    if obs_total <= 0 or base_total <= 0:
        return None
    p_obs = obs_nulls / obs_total
    p_base = base_nulls / base_total
    pooled = (obs_nulls + base_nulls) / (obs_total + base_total)
    denom = math.sqrt(pooled * (1.0 - pooled) * (1.0 / obs_total + 1.0 / base_total))
    if denom == 0.0:
        return 0.0 if p_obs == p_base else None
    return float((p_obs - p_base) / denom)


def summarize_distribution(values: Sequence[float]) -> dict[str, float | int | None]:
    if not values:
        return {
            "count": 0,
            "median": None,
            "p90": None,
            "p95": None,
            "p99": None,
            "max": None,
        }
    return {
        "count": len(values),
        "median": round(median(values) or 0.0, 6),
        "p90": round(quantile(values, 0.90) or 0.0, 6),
        "p95": round(quantile(values, 0.95) or 0.0, 6),
        "p99": round(quantile(values, 0.99) or 0.0, 6),
        "max": round(max(values), 6),
    }

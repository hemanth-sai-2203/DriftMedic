"""Temporal integrity & leakage-prevention tests for Phase 12 baselines."""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from analytics.anomaly_detection.baselines import (
    causal_weekday_history,
    chronological_split,
)
from analytics.anomaly_detection.detectors import evaluate_weekday_kpi_monitor
from analytics.anomaly_detection.models import AnomalyStatus


def _synthetic_daily() -> list[dict]:
    return [
        {"date_day": f"2011-01-{d:02d}", "weekday": (d % 7) + 1, "is_full_day_comparable": True, "kpis": {"gross_merchandise_sales": 1000.0 + d}}
        for d in range(1, 20)
    ] + [
        {"date_day": "2011-12-09", "weekday": 5, "is_full_day_comparable": False, "is_partial_boundary_day": True, "kpis": {"gross_merchandise_sales": 50.0}},
        {"date_day": "2011-04-29", "weekday": 5, "is_full_day_comparable": False, "kpis": None},
    ]


def test_chronological_split_excludes_partial_and_closed_days() -> None:
    series = _synthetic_daily()
    train, eval_days = chronological_split(
        series, training_end="2011-01-10", eval_start="2011-01-11", eval_end="2011-12-09"
    )
    assert max(d["date_day"] for d in train) < min(d["date_day"] for d in eval_days)
    all_dates = {d["date_day"] for d in train + eval_days}
    assert "2011-12-09" not in all_dates
    assert "2011-04-29" not in all_dates


def test_causal_weekday_history_never_uses_future_observations() -> None:
    series = _synthetic_daily()
    hist = causal_weekday_history(series, target_date="2011-01-15", target_weekday=2)
    assert all(d["date_day"] < "2011-01-15" for d in hist)
    assert all(d["weekday"] == 2 for d in hist)


def test_partial_day_and_small_weekday_sample_statuses() -> None:
    series = _synthetic_daily()
    partial_day = next(d for d in series if d["date_day"] == "2011-12-09")
    obs_p, anoms_p = evaluate_weekday_kpi_monitor(
        evaluation_id="t1", daily_series=series, target_day=partial_day
    )
    assert obs_p[0].status == AnomalyStatus.NOT_APPLICABLE
    assert not anoms_p

    early_day = series[0]
    obs_e, anoms_e = evaluate_weekday_kpi_monitor(
        evaluation_id="t2", daily_series=series, target_day=early_day
    )
    assert obs_e[0].status == AnomalyStatus.INSUFFICIENT_DATA
    assert not anoms_e

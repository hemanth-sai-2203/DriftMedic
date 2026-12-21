"""Chronological splitting, causal weekday baselines, and rolling-origin helpers."""

from __future__ import annotations

from typing import Any

DEFAULT_TRAINING_START = "2009-12-01"
DEFAULT_TRAINING_END = "2011-06-30"
DEFAULT_EVAL_START = "2011-07-01"
DEFAULT_EVAL_END = "2011-12-08"  # Excludes partial boundary day 2011-12-09


def chronological_split(
    daily_series: list[dict[str, Any]],
    *,
    training_end: str = DEFAULT_TRAINING_END,
    eval_start: str = DEFAULT_EVAL_START,
    eval_end: str = DEFAULT_EVAL_END,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Split comparable full trading days chronologically with zero temporal leakage."""
    comparable = [d for d in daily_series if d.get("is_full_day_comparable") and d.get("kpis") is not None]
    train = [d for d in comparable if d["date_day"] <= training_end]
    eval_days = [d for d in comparable if eval_start <= d["date_day"] <= eval_end]
    # Hard anti-leakage assertion
    if train and eval_days:
        max_train = max(d["date_day"] for d in train)
        min_eval = min(d["date_day"] for d in eval_days)
        if max_train >= min_eval:
            raise ValueError(f"Temporal leakage detected: max_train={max_train} >= min_eval={min_eval}")
    return train, eval_days


def causal_weekday_history(
    daily_series: list[dict[str, Any]],
    *,
    target_date: str,
    target_weekday: int,
) -> list[dict[str, Any]]:
    """Return strictly prior comparable trading days matching *target_weekday*."""
    return [
        d
        for d in daily_series
        if d.get("is_full_day_comparable")
        and d.get("kpis") is not None
        and d["date_day"] < target_date
        and d["weekday"] == target_weekday
    ]


def causal_prior_days(
    daily_series: list[dict[str, Any]],
    *,
    target_date: str,
) -> list[dict[str, Any]]:
    """Return all strictly prior comparable trading days before *target_date*."""
    return [
        d
        for d in daily_series
        if d.get("is_full_day_comparable")
        and d.get("kpis") is not None
        and d["date_day"] < target_date
    ]

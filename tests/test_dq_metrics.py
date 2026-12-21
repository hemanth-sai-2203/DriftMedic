"""Unit tests for all nine approved DQ metric groups (independent of scenarios)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from analytics.dq_engine.adapters import load_artifact_input
from analytics.dq_engine.metrics import calculate_metrics
from analytics.dq_engine.models import DQStatus, VALID_DQ_GROUP_IDS


def test_freshness_returns_deferred_when_metadata_absent(tmp_path: Path) -> None:
    art = tmp_path / "batch_ok.json"
    art.write_text(
        json.dumps(
            {
                "target_date": "2011-10-12",
                "is_expected_trading_day": True,
                "expected_batch_count": 1,
                "available_batch_count": 1,
            }
        ),
        encoding="utf-8",
    )
    eval_in = load_artifact_input(art)
    obs, _, _ = calculate_metrics(eval_in)
    g9 = [m for m in obs if m.metric_group == "GROUP_9_SIMULATED_FRESHNESS"]
    assert len(g9) == 1
    assert g9[0].status == DQStatus.DEFERRED
    assert g9[0].observed_value is None


def test_freshness_computes_exact_delay_when_present(tmp_path: Path) -> None:
    art = tmp_path / "replay_meta.json"
    art.write_text(
        json.dumps(
            {
                "expected_arrival_utc": "2011-10-13T02:00:00+00:00",
                "simulated_ingested_at_utc": "2011-10-13T18:00:00+00:00",
                "sla_threshold_hours": "4.00",
                "max_historical_invoice_date": "2011-10-12T17:15:00",
            }
        ),
        encoding="utf-8",
    )
    eval_in = load_artifact_input(art)
    obs, facts, _ = calculate_metrics(eval_in)
    g9 = [m for m in obs if m.metric_group == "GROUP_9_SIMULATED_FRESHNESS"]
    assert g9[0].status == DQStatus.FAIL
    assert g9[0].observed_value == "16.00"
    assert facts["freshness"]["sla_breached"] is True


def test_all_nine_groups_are_defined_and_valid() -> None:
    assert len(VALID_DQ_GROUP_IDS) == 9
    assert "GROUP_1_COLUMN_NULL_RATES" in VALID_DQ_GROUP_IDS
    assert "GROUP_9_SIMULATED_FRESHNESS" in VALID_DQ_GROUP_IDS

"""Unit tests for Phase 13 source-to-monitor data lineage graphs."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from analytics.root_cause.lineage import build_lineage_for_monitor


@pytest.mark.parametrize(
    ("monitor_id", "metric_name"),
    [
        ("M1_INVOICE_REVENUE_DISTRIBUTION", "invoice_revenue_psi"),
        ("M2_QUANTITY_DISTRIBUTION", "quantity_psi"),
        ("M3_UNIT_PRICE_DISTRIBUTION", "unit_price_psi"),
        ("M4_WEEKDAY_ROBUST_KPI", "gross_merchandise_sales"),
        ("M5_CUSTOMER_ID_NULL_RATE", "customer_id_null_rate"),
    ],
)
def test_verified_lineage_chains_for_all_five_monitors(monitor_id: str, metric_name: str) -> None:
    g = build_lineage_for_monitor(monitor_id, metric_name)
    node_ids = {n.node_id for n in g.nodes}
    assert "src_workbook" in node_ids
    assert "extract_phase3" in node_ids
    assert "raw_table" in node_ids
    assert "stg_canonical" in node_ids
    assert any(n.layer == "monitor" and n.name == monitor_id for n in g.nodes)
    # External ERP origin explicitly marked unavailable (never fabricated)
    assert g.complete is False
    assert any(n.availability == "UNAVAILABLE" for n in g.nodes)


def test_unknown_monitor_reports_unavailable_lineage() -> None:
    g = build_lineage_for_monitor("M99_UNKNOWN", "mystery_metric")
    assert g.complete is False
    assert any("No verified lineage mapping" in s for s in g.unavailable_segments)

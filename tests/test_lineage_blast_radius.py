"""Tests for Official Phase 13 deterministic column-level blast-radius engine."""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from analytics.lineage.blast_radius import calculate_blast_radius
from analytics.lineage.graph import build_project_lineage
from analytics.lineage.models import (
    ColumnEdge,
    ColumnNode,
    EvidenceKind,
    LineageProjectGraph,
    MappingType,
)

DBT_DIR = REPO_ROOT / "analytics" / "dbt"


def test_real_project_blast_radius_price_and_quantity() -> None:
    g = build_project_lineage(DBT_DIR)
    br_qty = calculate_blast_radius(g, relation="raw.online_retail_ii", column="quantity")
    assert br_qty.found_in_graph is True
    assert br_qty.distinct_affected_model_count == 7
    assert br_qty.distinct_affected_column_count == 31
    assert "col:model:stg_online_retail_ii__source_audit.quantity" in br_qty.directly_affected_columns
    assert "col:model:fct_daily_retail_kpis.net_merchandise_sales" in br_qty.transitively_affected_columns
    assert "col:model:fct_daily_retail_kpis.average_selling_price" in br_qty.transitively_affected_columns
    assert br_qty.directly_affected_columns and br_qty.transitively_affected_columns
    # No overlap between direct and transitive sets
    assert set(br_qty.directly_affected_columns).isdisjoint(set(br_qty.transitively_affected_columns))

    br_price = calculate_blast_radius(g, relation="raw.online_retail_ii", column="price")
    assert br_price.found_in_graph is True
    assert "col:model:fct_daily_retail_kpis.gross_merchandise_sales" in br_price.transitively_affected_columns
    assert "col:model:fct_daily_retail_kpis.return_value" in br_price.transitively_affected_columns

    # Unknown column reports found_in_graph=False with explicit limitation
    br_missing = calculate_blast_radius(g, relation="raw.online_retail_ii", column="nonexistent_col")
    assert br_missing.found_in_graph is False
    assert br_missing.distinct_affected_column_count == 0
    assert br_missing.unresolved_limitations


def test_diamond_paths_counted_once_and_unresolved_propagated() -> None:
    nodes = {
        f"col:model:{m}.{c}": ColumnNode(f"col:model:{m}.{c}", f"model:{m}", m, c, EvidenceKind.SQL_PARSED)
        for m, c in (("src", "a"), ("mid1", "b"), ("mid2", "c"), ("end", "d"))
    }
    edges = (
        ColumnEdge("col:model:src.a", "col:model:mid1.b", "mid1", MappingType.DIRECT, EvidenceKind.SQL_PARSED),
        ColumnEdge("col:model:src.a", "col:model:mid2.c", "mid2", MappingType.DIRECT, EvidenceKind.SQL_PARSED),
        ColumnEdge("col:model:mid1.b", "col:model:end.d", "end", MappingType.MULTI_INPUT, EvidenceKind.PARTIALLY_RESOLVED),
        ColumnEdge("col:model:mid2.c", "col:model:end.d", "end", MappingType.MULTI_INPUT, EvidenceKind.SQL_PARSED),
    )
    g = LineageProjectGraph("diamond", "postgres", "test", {}, nodes, (), edges)
    res = calculate_blast_radius(g, relation="src", column="a")
    assert res.distinct_affected_column_count == 3  # mid1.b, mid2.c, end.d counted once
    assert res.distinct_affected_model_count == 3
    assert len(res.dependency_paths) == 4
    assert any("PARTIALLY_RESOLVED" in lim for lim in res.unresolved_limitations)

    # Leaf node has zero downstream impact
    leaf = calculate_blast_radius(g, relation="end", column="d")
    assert leaf.found_in_graph is True
    assert leaf.distinct_affected_column_count == 0

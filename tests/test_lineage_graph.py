"""Tests for Official Phase 13 graph construction, traversal, cycles, and real dbt repo."""

from __future__ import annotations

import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from analytics.lineage.cli import main as lineage_cli
from analytics.lineage.graph import (
    build_project_lineage,
    get_downstream_models,
    get_upstream_models,
)
from analytics.lineage.models import EvidenceKind, LineageProjectGraph, ModelEdge, ModelNode
from analytics.lineage.report import serialize_graph_json

DBT_DIR = REPO_ROOT / "analytics" / "dbt"


def test_real_dbt_project_lineage_and_determinism() -> None:
    g1 = build_project_lineage(DBT_DIR)
    g2 = build_project_lineage(DBT_DIR)

    s = g1.summary()
    assert s["dbt_models_discovered"] == 9
    assert s["models_parsed"] == 9
    assert s["models_failed"] == 0
    assert s["sources_discovered"] == 3
    assert s["seeds_discovered"] == 4
    assert s["column_edges"] > 100
    assert s["model_edges"] >= 15

    # Exact byte-for-byte deterministic serialization (no timestamps)
    assert serialize_graph_json(g1) == serialize_graph_json(g2)

    # Upstream/downstream traversal on real dbt DAG
    up = get_upstream_models(g1, "model:fct_daily_retail_kpis")
    assert "source:raw.online_retail_ii" in up
    assert "model:stg_online_retail_ii" in up
    assert "seed:trading_calendar_exceptions" in up

    down = get_downstream_models(g1, "source:raw.online_retail_ii")
    assert "model:stg_online_retail_ii__source_audit" in down
    assert "model:fct_daily_retail_kpis" in down


def test_cycle_safe_traversal() -> None:
    n_a = ModelNode("model:a", "a", "model", "staging", None, "view", "PARSED", ("x",))
    n_b = ModelNode("model:b", "b", "model", "staging", None, "view", "PARSED", ("x",))
    g = LineageProjectGraph(
        project_name="cycle_test",
        dialect="postgres",
        sqlglot_version="test",
        model_nodes={"model:a": n_a, "model:b": n_b},
        column_nodes={},
        model_edges=(
            ModelEdge("model:a", "model:b", "ref", EvidenceKind.DBT_METADATA),
            ModelEdge("model:b", "model:a", "ref", EvidenceKind.DBT_METADATA),
        ),
        column_edges=(),
    )
    assert get_downstream_models(g, "model:a") == ["model:b"]
    assert get_upstream_models(g, "model:a") == ["model:b"]


def test_lineage_cli_commands(tmp_path: Path, capsys) -> None:
    out_file = tmp_path / "lineage.json"
    assert lineage_cli(["--dbt-dir", str(DBT_DIR), "export", "--output", str(out_file)]) == 0
    assert out_file.is_file()
    capsys.readouterr()

    assert lineage_cli(["--dbt-dir", str(DBT_DIR), "inspect", "--model", "fct_daily_retail_kpis", "--column", "net_merchandise_sales"]) == 0
    ins = json.loads(capsys.readouterr().out)
    assert "col:source:raw.online_retail_ii.price" in ins["upstream_columns"]
    assert "col:source:raw.online_retail_ii.quantity" in ins["upstream_columns"]

    assert lineage_cli(["--dbt-dir", str(DBT_DIR), "inspect", "--model", "does_not_exist"]) == 1

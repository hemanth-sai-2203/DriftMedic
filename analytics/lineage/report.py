"""Deterministic JSON and Markdown serialization for Phase 13 lineage reports."""

from __future__ import annotations

import json
from pathlib import Path

from analytics.lineage.models import LineageProjectGraph


def serialize_graph_json(graph: LineageProjectGraph) -> str:
    """Serialize LineageProjectGraph deterministically (no wall-clock timestamps)."""
    return json.dumps(graph.to_dict(), indent=2, sort_keys=True) + "\n"


def write_graph_json(graph: LineageProjectGraph, output_path: Path) -> Path:
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(serialize_graph_json(graph), encoding="utf-8")
    return out.resolve()


def render_markdown_summary(graph: LineageProjectGraph) -> str:
    s = graph.summary()
    lines = [
        f"# DriftMedic — SQL & Column Lineage Summary (`{s['project_name']}`)",
        "",
        f"- **SQLGlot Version:** `{s['sqlglot_version']}` (`{s['dialect']}` dialect)",
        f"- **dbt Models Discovered:** `{s['dbt_models_discovered']}` "
        f"(PARSED=`{s['models_parsed']}`, PARTIAL=`{s['models_partial']}`, FAILED=`{s['models_failed']}`)",
        f"- **Sources / Seeds:** `{s['sources_discovered']}` / `{s['seeds_discovered']}`",
        f"- **Model Edges / Column Nodes / Column Edges:** "
        f"`{s['model_edges']}` / `{s['column_nodes']}` / `{s['column_edges']}`",
        f"- **Diagnostics:** `{s['diagnostics_count']}`",
        "",
        "## Models",
        "",
        "| Model | Layer | Materialization | Parse Status | Columns |",
        "|---|---|---|---|---:|",
    ]
    for nid in sorted(graph.model_nodes):
        n = graph.model_nodes[nid]
        if n.node_type != "model":
            continue
        lines.append(
            f"| `{n.name}` | `{n.layer}` | `{n.materialization}` | `{n.parse_status}` | {len(n.columns)} |"
        )
    if graph.diagnostics:
        lines.extend(["", "## Diagnostics", ""])
        for d in graph.diagnostics:
            lines.append(f"- `{d.model_name}` [`{d.severity.value}` / `{d.code}`]: {d.message}")
    lines.append("")
    return "\n".join(lines)

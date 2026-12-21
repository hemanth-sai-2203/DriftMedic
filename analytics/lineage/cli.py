"""Offline CLI for Official Phase 13 SQL Analysis, Column Lineage & Blast Radius."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

from analytics.lineage.blast_radius import calculate_blast_radius
from analytics.lineage.graph import (
    build_project_lineage,
    get_downstream_columns,
    get_downstream_models,
    get_upstream_columns,
    get_upstream_models,
)
from analytics.lineage.report import write_graph_json

DEFAULT_DBT_DIR = Path(__file__).resolve().parents[1] / "dbt"


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python -m analytics.lineage.cli",
        description="DriftMedic Official Phase 13 — Offline SQLGlot Column Lineage & Blast-Radius CLI.",
    )
    p.add_argument("--dbt-dir", type=Path, default=DEFAULT_DBT_DIR)
    p.add_argument("--dialect", default="postgres")
    sub = p.add_subparsers(dest="command", required=True)

    p_build = sub.add_parser("build", help="Build lineage graph and optionally export JSON.")
    p_build.add_argument("--output", type=Path, default=None)

    sub.add_parser("summary", help="Print dependency and parse coverage summary JSON.")

    p_ins = sub.add_parser("inspect", help="Inspect upstream/downstream lineage for a model or column.")
    p_ins.add_argument("--model", required=True)
    p_ins.add_argument("--column", default=None)

    p_br = sub.add_parser("blast-radius", help="Calculate downstream blast radius for a column.")
    p_br.add_argument("--relation", required=True)
    p_br.add_argument("--column", required=True)

    p_exp = sub.add_parser("export", help="Export full deterministic lineage graph JSON.")
    p_exp.add_argument("--output", type=Path, required=True)

    return p


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        graph = build_project_lineage(args.dbt_dir, dialect=args.dialect)

        if args.command in ("build", "summary"):
            payload = graph.summary()
            if args.command == "build" and args.output:
                out_path = write_graph_json(graph, args.output)
                payload = {**payload, "output_path": str(out_path)}
            print(json.dumps(payload, indent=2, sort_keys=True))
            return 0

        if args.command == "export":
            out_path = write_graph_json(graph, args.output)
            print(json.dumps({"exported": True, "output_path": str(out_path), "summary": graph.summary()}, indent=2, sort_keys=True))
            return 0

        if args.command == "inspect":
            target = args.model.strip()
            candidates = [target, f"model:{target}", f"source:{target}", f"seed:{target}"]
            mnid = next((c for c in candidates if c in graph.model_nodes), None)
            if mnid is None:
                print(json.dumps({"error": f"Relation '{target}' not found in lineage graph."}), file=sys.stderr)
                return 1
            if args.column:
                cid = f"col:{mnid}.{args.column.strip()}"
                if cid not in graph.column_nodes:
                    print(json.dumps({"error": f"Column '{cid}' not found in lineage graph."}), file=sys.stderr)
                    return 1
                print(
                    json.dumps(
                        {
                            "column_id": cid,
                            "upstream_columns": get_upstream_columns(graph, cid),
                            "downstream_columns": get_downstream_columns(graph, cid),
                        },
                        indent=2,
                        sort_keys=True,
                    )
                )
                return 0
            print(
                json.dumps(
                    {
                        "node": graph.model_nodes[mnid].to_dict(),
                        "upstream_models": get_upstream_models(graph, mnid),
                        "downstream_models": get_downstream_models(graph, mnid),
                    },
                    indent=2,
                    sort_keys=True,
                )
            )
            return 0

        if args.command == "blast-radius":
            res = calculate_blast_radius(graph, relation=args.relation, column=args.column)
            print(json.dumps(res.to_dict(), indent=2, sort_keys=True))
            return 0 if res.found_in_graph else 1

    except Exception as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 1

    return 2


if __name__ == "__main__":
    raise SystemExit(main())

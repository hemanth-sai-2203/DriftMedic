"""CLI for DriftMedic Phase 13 Anomaly Root-Cause Analysis and Data Lineage."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from analytics.root_cause.analyzer import RootCauseAnalyzer
from analytics.root_cause.lineage import build_lineage_for_monitor
from analytics.root_cause.models import RootCauseEngineError
from analytics.root_cause.rca_engine import DeterministicRCAEngine
from analytics.root_cause.reports import DEFAULT_RCA_OUTPUT_ROOT, RootCauseReportManager


def _print_json(payload: Any) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True, default=str))


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python -m analytics.root_cause.cli",
        description="DriftMedic Phase 13 offline root-cause & lineage CLI.",
    )
    p.add_argument("--output-root", type=Path, default=DEFAULT_RCA_OUTPUT_ROOT)
    sub = p.add_subparsers(dest="command", required=True)

    p_an = sub.add_parser("analyze-report", help="Analyze a Phase 12 anomaly evaluation JSON report.")
    p_an.add_argument("report_path")
    p_an.add_argument("--investigation-id", default=None)

    p_lin = sub.add_parser("lineage", help="Display verified lineage graph for a monitor and metric.")
    p_lin.add_argument("monitor_id")
    p_lin.add_argument("metric_name")

    p_show = sub.add_parser("show", help="Show a stored investigation JSON report.")
    p_show.add_argument("investigation_id")

    sub.add_parser("list", help="List stored investigation reports.")

    p_val = sub.add_parser("validate", help="Validate a stored investigation report schema.")
    p_val.add_argument("investigation_id")

    p_cmp = sub.add_parser("compare", help="Compare two investigation reports for determinism.")
    p_cmp.add_argument("investigation_id_1")
    p_cmp.add_argument("investigation_id_2")

    p_diag = sub.add_parser("diagnose", help="Run Official Phase 14 deterministic RCA over Phase 11/12/13 evidence.")
    p_diag.add_argument("--incident-id", required=True)
    p_diag.add_argument("--dq-report", type=Path, default=None)
    p_diag.add_argument("--anomaly-report", type=Path, default=None)
    p_diag.add_argument("--dbt-dir", type=Path, default=None)
    p_diag.add_argument("--json-out", type=Path, default=None)
    p_diag.add_argument("--md-out", type=Path, default=None)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        analyzer = RootCauseAnalyzer(output_root=args.output_root)
        reports = RootCauseReportManager(args.output_root)

        if args.command == "analyze-report":
            rep, jp, mp = analyzer.analyze_report_file(
                args.report_path, investigation_id=args.investigation_id
            )
            _print_json(
                {
                    "investigation_id": rep.investigation_id,
                    "explanation_count": rep.explanation_count,
                    "json_report": str(jp),
                    "markdown_report": str(mp),
                }
            )
            return 0
        if args.command == "lineage":
            _print_json(build_lineage_for_monitor(args.monitor_id, args.metric_name).to_dict())
            return 0
        if args.command == "show":
            _print_json(reports.load_report(args.investigation_id))
            return 0
        if args.command == "list":
            _print_json(reports.list_reports())
            return 0
        if args.command == "validate":
            d = reports.load_report(args.investigation_id)
            _print_json({"investigation_id": d["investigation_id"], "valid": True})
            return 0
        if args.command == "compare":
            r1 = reports.load_report(args.investigation_id_1)
            r2 = reports.load_report(args.investigation_id_2)
            res = reports.compare_reports(r1, r2)
            _print_json(res)
            return 0 if res["equivalent"] else 1
        if args.command == "diagnose":
            dq_data = json.loads(args.dq_report.read_text(encoding="utf-8")) if args.dq_report else None
            anom_data = json.loads(args.anomaly_report.read_text(encoding="utf-8")) if args.anomaly_report else None
            lin_graph = None
            if args.dbt_dir is not None:
                from analytics.lineage.graph import build_project_lineage

                lin_graph = build_project_lineage(args.dbt_dir)
            report = DeterministicRCAEngine().analyze(
                incident_id=args.incident_id,
                dq_report=dq_data,
                anomaly_report=anom_data,
                lineage_graph=lin_graph,
            )
            if args.json_out:
                DeterministicRCAEngine.write_report(
                    report, json_path=args.json_out, md_path=args.md_out
                )
            _print_json(report.to_dict())
            return 0
    except RootCauseEngineError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 1


if __name__ == "__main__":
    raise SystemExit(main())

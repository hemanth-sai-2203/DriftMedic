"""Command-line interface for DriftMedic Phase 11 Deterministic DQ Engine."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from analytics.dq_engine.evaluator import DQEvaluator
from analytics.dq_engine.models import DQEngineError, DQStatus
from analytics.dq_engine.reports import DEFAULT_EVALUATIONS_ROOT, ReportManager
from analytics.fault_injection.isolation import DEFAULT_BASELINE_DIR, DEFAULT_FAULT_LAB_ROOT


def _print_json(payload: Any) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True, default=str))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m analytics.dq_engine.cli",
        description="DriftMedic Phase 11 offline deterministic DQ engine CLI.",
    )
    parser.add_argument("--baseline-dir", type=Path, default=DEFAULT_BASELINE_DIR)
    parser.add_argument("--fault-lab-root", type=Path, default=DEFAULT_FAULT_LAB_ROOT)
    parser.add_argument("--output-root", type=Path, default=DEFAULT_EVALUATIONS_ROOT)

    sub = parser.add_subparsers(dest="command", required=True)

    p_base = sub.add_parser("evaluate-baseline", help="Evaluate immutable clean baseline.")
    p_base.add_argument("--evaluation-id", default=None)

    p_run = sub.add_parser("evaluate-run", help="Evaluate a Phase 10 fault/control run.")
    p_run.add_argument("run_id")
    p_run.add_argument("--evaluation-id", default=None)

    p_art = sub.add_parser("evaluate-artifact", help="Evaluate a standalone JSON/JSONL.GZ artifact.")
    p_art.add_argument("artifact_path", type=Path)
    p_art.add_argument("--evaluation-id", default=None)

    p_show = sub.add_parser("show", help="Show a stored DQ evaluation JSON report.")
    p_show.add_argument("evaluation_id")

    sub.add_parser("list", help="List stored DQ evaluation reports.")

    p_val = sub.add_parser("validate", help="Validate report schema and evidence checksums.")
    p_val.add_argument("evaluation_id")

    p_cmp = sub.add_parser("compare", help="Compare two DQ evaluations for determinism.")
    p_cmp.add_argument("evaluation_id_1")
    p_cmp.add_argument("evaluation_id_2")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        evaluator = DQEvaluator(
            output_root=args.output_root,
            baseline_dir=args.baseline_dir,
            fault_lab_root=args.fault_lab_root,
        )
        reports = ReportManager(args.output_root)

        if args.command == "evaluate-baseline":
            summary, jpath, mpath = evaluator.evaluate_baseline(evaluation_id=args.evaluation_id)
            _print_json(
                {
                    "evaluation_id": summary.evaluation_id,
                    "overall_status": summary.overall_status.value,
                    "findings_summary": summary.findings_summary,
                    "json_report": str(jpath),
                    "markdown_report": str(mpath),
                }
            )
            return 0 if summary.overall_status == DQStatus.PASS else 1

        if args.command == "evaluate-run":
            summary, jpath, mpath = evaluator.evaluate_run(
                args.run_id, evaluation_id=args.evaluation_id
            )
            _print_json(
                {
                    "evaluation_id": summary.evaluation_id,
                    "run_id": summary.run_id,
                    "overall_status": summary.overall_status.value,
                    "findings_summary": summary.findings_summary,
                    "json_report": str(jpath),
                    "markdown_report": str(mpath),
                }
            )
            return 0 if summary.overall_status == DQStatus.PASS else 1

        if args.command == "evaluate-artifact":
            summary, jpath, mpath = evaluator.evaluate_artifact(
                args.artifact_path, evaluation_id=args.evaluation_id
            )
            _print_json(
                {
                    "evaluation_id": summary.evaluation_id,
                    "overall_status": summary.overall_status.value,
                    "findings_summary": summary.findings_summary,
                    "json_report": str(jpath),
                    "markdown_report": str(mpath),
                }
            )
            return 0 if summary.overall_status == DQStatus.PASS else 1

        if args.command == "show":
            _print_json(reports.load_report(args.evaluation_id))
            return 0

        if args.command == "list":
            _print_json(reports.list_reports())
            return 0

        if args.command == "validate":
            data = reports.load_report(args.evaluation_id)
            ev_check = reports.validate_evidence_artifacts(data)
            _print_json({"evaluation_id": data["evaluation_id"], **ev_check})
            return 0 if ev_check["valid"] else 1

        if args.command == "compare":
            r1 = reports.load_report(args.evaluation_id_1)
            r2 = reports.load_report(args.evaluation_id_2)
            rep = reports.compare_reports(r1, r2)
            _print_json(rep)
            return 0 if rep["equivalent"] else 1

    except DQEngineError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    return 1


if __name__ == "__main__":
    raise SystemExit(main())

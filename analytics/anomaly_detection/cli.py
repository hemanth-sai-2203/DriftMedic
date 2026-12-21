"""CLI for DriftMedic Phase 12 Statistical Anomaly Detection."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from analytics.anomaly_detection.evaluator import AnomalyEvaluator
from analytics.anomaly_detection.models import AnomalyEngineError
from analytics.anomaly_detection.reports import AnomalyReportManager, DEFAULT_ANOMALY_OUTPUT_ROOT
from analytics.fault_injection.isolation import DEFAULT_BASELINE_DIR, DEFAULT_FAULT_LAB_ROOT


def _print_json(payload: Any) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True, default=str))


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python -m analytics.anomaly_detection.cli",
        description="DriftMedic Phase 12 offline statistical anomaly detection CLI.",
    )
    p.add_argument("--baseline-dir", type=Path, default=DEFAULT_BASELINE_DIR)
    p.add_argument("--fault-lab-root", type=Path, default=DEFAULT_FAULT_LAB_ROOT)
    p.add_argument("--output-root", type=Path, default=DEFAULT_ANOMALY_OUTPUT_ROOT)

    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("calibrate", help="Calibrate statistical thresholds from chronological training split.")
    p_b = sub.add_parser("evaluate-baseline", help="Evaluate clean baseline statistically.")
    p_b.add_argument("--evaluation-id", default=None)
    p_r = sub.add_parser("evaluate-run", help="Evaluate a Phase 10 fault/control run.")
    p_r.add_argument("run_id")
    p_r.add_argument("--evaluation-id", default=None)
    p_a = sub.add_parser("evaluate-artifact", help="Evaluate a standalone artifact.")
    p_a.add_argument("artifact_path", type=Path)
    sub.add_parser("backtest", help="Run rolling-origin chronological backtest.")
    p_s = sub.add_parser("show", help="Show stored anomaly evaluation JSON.")
    p_s.add_argument("evaluation_id")
    sub.add_parser("list", help="List stored anomaly evaluation reports.")
    p_v = sub.add_parser("validate", help="Validate stored anomaly report schema.")
    p_v.add_argument("evaluation_id")
    p_c = sub.add_parser("compare", help="Compare two anomaly evaluation reports.")
    p_c.add_argument("evaluation_id_1")
    p_c.add_argument("evaluation_id_2")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        ev = AnomalyEvaluator(
            output_root=args.output_root,
            baseline_dir=args.baseline_dir,
            fault_lab_root=args.fault_lab_root,
        )
        rep = AnomalyReportManager(args.output_root)

        if args.command == "calibrate":
            cal, path = ev.calibrate()
            _print_json({"calibration_fingerprint": cal["calibration_fingerprint"], "training_period": cal["training_period"], "saved_to": str(path)})
            return 0
        if args.command == "evaluate-baseline":
            s, jp, mp = ev.evaluate_baseline(evaluation_id=args.evaluation_id)
            _print_json({"evaluation_id": s.evaluation_id, "overall_status": s.overall_status.value, "anomaly_count": len(s.anomalies), "json_report": str(jp), "markdown_report": str(mp)})
            return 0
        if args.command == "evaluate-run":
            s, jp, mp = ev.evaluate_run(args.run_id, evaluation_id=args.evaluation_id)
            _print_json({"evaluation_id": s.evaluation_id, "overall_status": s.overall_status.value, "anomaly_count": len(s.anomalies), "json_report": str(jp), "markdown_report": str(mp)})
            return 0
        if args.command == "evaluate-artifact":
            s, jp, mp = ev.evaluate_artifact(args.artifact_path)
            _print_json({"evaluation_id": s.evaluation_id, "overall_status": s.overall_status.value, "json_report": str(jp), "markdown_report": str(mp)})
            return 0
        if args.command == "backtest":
            _print_json(ev.backtest())
            return 0
        if args.command == "show":
            _print_json(rep.load_report(args.evaluation_id))
            return 0
        if args.command == "list":
            _print_json(rep.list_reports())
            return 0
        if args.command == "validate":
            d = rep.load_report(args.evaluation_id)
            _print_json({"evaluation_id": d["evaluation_id"], "valid": True})
            return 0
        if args.command == "compare":
            r1 = rep.load_report(args.evaluation_id_1)
            r2 = rep.load_report(args.evaluation_id_2)
            cmp_res = rep.compare_reports(r1, r2)
            _print_json(cmp_res)
            return 0 if cmp_res["equivalent"] else 1
    except AnomalyEngineError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 1


if __name__ == "__main__":
    raise SystemExit(main())

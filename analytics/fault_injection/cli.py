"""Command-line interface for DriftMedic Phase 10 fault injection & replay."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from analytics.fault_injection.catalogue import CatalogueManager
from analytics.fault_injection.isolation import DEFAULT_BASELINE_DIR, DEFAULT_FAULT_LAB_ROOT
from analytics.fault_injection.models import ExecutionStatus, FaultInjectionError
from analytics.fault_injection.replay import ReplayManager
from analytics.fault_injection.runner import ScenarioRunner
from analytics.validate_fault_scenarios import DEFAULT_CATALOGUE_PATH


def _print_json(payload: Any) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True, default=str))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m analytics.fault_injection.cli",
        description="DriftMedic Phase 10 offline fault injection and replay CLI.",
    )
    parser.add_argument(
        "--catalogue",
        type=Path,
        default=DEFAULT_CATALOGUE_PATH,
        help="Path to canonical fault_scenarios.yaml",
    )
    parser.add_argument(
        "--baseline-dir",
        type=Path,
        default=DEFAULT_BASELINE_DIR,
        help="Immutable Phase 3 raw landing directory",
    )
    parser.add_argument(
        "--artifacts-root",
        type=Path,
        default=DEFAULT_FAULT_LAB_ROOT,
        help="Isolated output root for fault-lab workspaces, artifacts, and manifests",
    )

    sub = parser.add_subparsers(dest="command", required=True)

    p_list = sub.add_parser("list", help="List scenarios with optional filters.")
    p_list.add_argument("--type", dest="scenario_type", choices=["FAULT", "CONTROL"])
    p_list.add_argument("--layer", dest="injection_layer")
    p_list.add_argument("--family", dest="fault_family")

    p_plan = sub.add_parser("plan", help="Dry-run plan a scenario without writing files.")
    p_plan.add_argument("scenario_id")

    p_run = sub.add_parser("run", help="Execute a fault or control scenario in isolation.")
    p_run.add_argument("scenario_id")
    p_run.add_argument("--run-id", default=None)
    p_run.add_argument(
        "--cleanup-workspace",
        action="store_true",
        help="Clean up the disposable workspace after manifest & identifier capture.",
    )

    p_replay = sub.add_parser("replay", help="Deterministically replay a prior run from baseline.")
    p_replay.add_argument("run_id")
    p_replay.add_argument("--new-run-id", default=None)
    p_replay.add_argument("--cleanup-workspace", action="store_true")
    p_replay.add_argument("--allow-changed-baseline", action="store_true")

    p_compare = sub.add_parser("compare", help="Compare two execution runs for data equivalence.")
    p_compare.add_argument("run_id_1")
    p_compare.add_argument("run_id_2")

    p_val = sub.add_parser("validate", help="Validate an existing execution manifest & artifacts.")
    p_val.add_argument("run_id")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.command == "list":
            cat = CatalogueManager(args.catalogue)
            items = cat.list_scenarios(
                scenario_type=args.scenario_type,
                injection_layer=args.injection_layer,
                fault_family=args.fault_family,
            )
            _print_json(
                [
                    {
                        "scenario_id": s.scenario_id,
                        "scenario_type": s.scenario_type,
                        "scenario_name": s.scenario_name,
                        "injection_layer": s.injection_layer,
                        "remediation_mode": s.remediation_mode,
                        "severity": s.severity,
                    }
                    for s in items
                ]
            )
            return 0

        if args.command == "plan":
            runner = ScenarioRunner(
                catalogue_path=args.catalogue,
                baseline_dir=args.baseline_dir,
                fault_lab_root=args.artifacts_root,
            )
            _print_json(runner.plan_scenario(args.scenario_id))
            return 0

        if args.command == "run":
            runner = ScenarioRunner(
                catalogue_path=args.catalogue,
                baseline_dir=args.baseline_dir,
                fault_lab_root=args.artifacts_root,
            )
            res = runner.run_scenario(
                args.scenario_id,
                run_id=args.run_id,
                retain_artifacts=not args.cleanup_workspace,
            )
            _print_json(
                {
                    "run_id": res.run_id,
                    "scenario_id": res.scenario_id,
                    "execution_status": res.execution_status.value,
                    "manifest_path": str(res.manifest_path),
                    "workspace_dir": str(res.workspace_dir) if res.workspace_dir else None,
                    "validation_results": res.manifest.get("validation_results"),
                    "error_details": res.manifest.get("error_details"),
                }
            )
            return 0 if res.execution_status == ExecutionStatus.SUCCEEDED else 1

        if args.command == "replay":
            mgr = ReplayManager(
                catalogue_path=args.catalogue,
                baseline_dir=args.baseline_dir,
                fault_lab_root=args.artifacts_root,
            )
            res = mgr.replay_run(
                args.run_id,
                new_run_id=args.new_run_id,
                retain_artifacts=not args.cleanup_workspace,
                allow_changed_baseline=args.allow_changed_baseline,
            )
            _print_json(
                {
                    "replayed_from": args.run_id,
                    "run_id": res.run_id,
                    "scenario_id": res.scenario_id,
                    "execution_status": res.execution_status.value,
                    "manifest_path": str(res.manifest_path),
                    "validation_results": res.manifest.get("validation_results"),
                }
            )
            return 0 if res.execution_status == ExecutionStatus.SUCCEEDED else 1

        if args.command == "compare":
            mgr = ReplayManager(
                catalogue_path=args.catalogue,
                baseline_dir=args.baseline_dir,
                fault_lab_root=args.artifacts_root,
            )
            report = mgr.compare_runs(args.run_id_1, args.run_id_2)
            _print_json(report)
            return 0 if report["data_equivalent"] else 1

        if args.command == "validate":
            mgr = ReplayManager(
                catalogue_path=args.catalogue,
                baseline_dir=args.baseline_dir,
                fault_lab_root=args.artifacts_root,
            )
            report = mgr.validate_run(args.run_id)
            _print_json(report)
            return 0 if report["valid"] else 1

    except FaultInjectionError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    return 1


if __name__ == "__main__":
    raise SystemExit(main())

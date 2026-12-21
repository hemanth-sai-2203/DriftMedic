"""CLI for DriftMedic Phase 15 Offline Fixture Sandbox (non-mutating audits only)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

from analytics.fault_injection.isolation import DEFAULT_BASELINE_DIR
from analytics.remediation.reports import RemediationReportManager
from analytics.sandbox.artifacts import DEFAULT_SANDBOX_ROOT, ArtifactBundleManager
from analytics.sandbox.models import SandboxError
from analytics.sandbox.policy import SandboxPolicyEnforcer
from analytics.sandbox.runner import OfflineSandboxRunner


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m analytics.sandbox.cli",
        description=(
            "DriftMedic Phase 15 — Offline Fixture Sandbox CLI "
            "(read-only audits only; no live DB, Neon, SQL, or dbt execution)."
        ),
    )
    parser.add_argument("--sandbox-root", type=Path, default=DEFAULT_SANDBOX_ROOT)
    parser.add_argument("--baseline-dir", type=Path, default=DEFAULT_BASELINE_DIR)
    sub = parser.add_subparsers(dest="command", required=True)

    p_bnd = sub.add_parser("create-bundle", help="Bundle Phase 12/13/14 JSON reports with SHA-256 checksums.")
    p_bnd.add_argument("--evaluation", type=Path, required=True)
    p_bnd.add_argument("--investigation", type=Path, required=True)
    p_bnd.add_argument("--plan", type=Path, required=True)
    p_bnd.add_argument("--output", type=Path, default=None)

    p_vb = sub.add_parser("verify-bundle", help="Re-verify SHA-256 checksums for an artifact bundle.")
    p_vb.add_argument("bundle", type=Path)

    p_cr = sub.add_parser("check-readiness", help="Check policy, role, TTL, and SoD readiness.")
    p_cr.add_argument("bundle", type=Path)
    p_cr.add_argument("recommendation_id")
    p_cr.add_argument("--executor-id", required=True)

    p_run = sub.add_parser("run-offline", help="Run read-only offline fixture sandbox verification.")
    p_run.add_argument("bundle", type=Path)
    p_run.add_argument("recommendation_id")
    p_run.add_argument("--executor-id", required=True)
    p_run.add_argument("--sandbox-run-id", default=None)
    p_run.add_argument("--cleanup", action="store_true")

    sub.add_parser("list", help="List saved offline sandbox verification runs.")

    p_show = sub.add_parser("show", help="Show a saved sandbox_result.json.")
    p_show.add_argument("result_path", type=Path)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        bundles = ArtifactBundleManager(sandbox_root=args.sandbox_root)
        runner = OfflineSandboxRunner(
            sandbox_root=args.sandbox_root,
            baseline_dir=args.baseline_dir,
        )

        if args.command == "create-bundle":
            manifest, path = bundles.create_bundle(
                evaluation_path=args.evaluation,
                investigation_path=args.investigation,
                remediation_plan_path=args.plan,
                output_path=args.output,
            )
            print(
                json.dumps(
                    {
                        "bundle_id": manifest.bundle_id,
                        "bundle_path": str(path),
                        "dataset_fingerprint": manifest.dataset_fingerprint,
                        "checksum_integrity_note": manifest.checksum_integrity_note,
                    },
                    indent=2,
                )
            )
            return 0

        if args.command == "verify-bundle":
            manifest = bundles.verify_bundle(args.bundle)
            print(json.dumps({"valid": True, "bundle_id": manifest.bundle_id}, indent=2))
            return 0

        if args.command == "check-readiness":
            bundle = bundles.verify_bundle(args.bundle)
            plan = RemediationReportManager().load_plan_object(bundle.remediation_plan_ref.path)
            rec = next(
                (r for r in plan.recommendations if r.recommendation_id == args.recommendation_id),
                None,
            )
            if rec is None:
                raise SandboxError(f"Recommendation '{args.recommendation_id}' not found.")
            identities = SandboxPolicyEnforcer().check_readiness(
                rec=rec,
                executor_id=args.executor_id,
                plan_completed_at_utc=plan.completed_at_utc,
            )
            print(json.dumps({"ready": True, "identities": identities}, indent=2))
            return 0

        if args.command == "run-offline":
            res, rpath = runner.run_verification(
                bundle_path=args.bundle,
                recommendation_id=args.recommendation_id,
                executor_id=args.executor_id,
                sandbox_run_id=args.sandbox_run_id,
                cleanup_on_success=args.cleanup,
            )
            print(
                json.dumps(
                    {
                        "sandbox_run_id": res.sandbox_run_id,
                        "status": res.status.value,
                        "data_modified": res.data_modified,
                        "live_execution_enabled": res.live_execution_enabled,
                        "action_execution_enabled": res.action_execution_enabled,
                        "result_path": str(rpath),
                    },
                    indent=2,
                )
            )
            return 0

        if args.command == "list":
            print(json.dumps(runner.list_runs(), indent=2))
            return 0

        if args.command == "show":
            p = Path(args.result_path)
            if not p.is_file():
                raise SandboxError(f"Sandbox result not found: '{p}'.")
            print(p.read_text(encoding="utf-8"))
            return 0

    except SandboxError as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 1

    return 2


if __name__ == "__main__":
    raise SystemExit(main())

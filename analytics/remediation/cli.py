"""Command-line interface for DriftMedic Phase 14 Controlled Remediation."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

from analytics.remediation.dry_run import execute_dry_run
from analytics.remediation.models import ActionStatus, Recommendation, RemediationError
from analytics.remediation.recommender import RemediationRecommender
from analytics.remediation.reports import (
    DEFAULT_REMEDIATION_OUTPUT_ROOT,
    RemediationReportManager,
)
from analytics.remediation.workflow import apply_approval, transition_status


def _find_rec(recs: list[Recommendation], rec_id: str) -> Recommendation:
    for r in recs:
        if r.recommendation_id == rec_id:
            return r
    raise RemediationError(f"Recommendation '{rec_id}' not found in plan.")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m analytics.remediation.cli",
        description="DriftMedic Phase 14 — Controlled Remediation & Action Management CLI (offline, dry-run only).",
    )
    parser.add_argument(
        "--output-root",
        type=Path,
        default=DEFAULT_REMEDIATION_OUTPUT_ROOT,
        help="Directory for remediation plan JSON/Markdown artifacts.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_rec = sub.add_parser("recommend", help="Generate remediation plan from a Phase 13 report.")
    p_rec.add_argument("investigation", help="Phase 13 investigation_id or JSON path.")
    p_rec.add_argument("--plan-id", default=None, help="Optional explicit plan_id override.")

    sub.add_parser("list", help="List saved remediation plans.")

    p_show = sub.add_parser("show", help="Print a saved remediation plan JSON.")
    p_show.add_argument("plan", help="plan_id or JSON path.")

    p_tr = sub.add_parser("transition", help="Transition a recommendation status explicitly.")
    p_tr.add_argument("plan", help="plan_id or JSON path.")
    p_tr.add_argument("recommendation_id", help="Target recommendation_id.")
    p_tr.add_argument("new_status", choices=[s.value for s in ActionStatus])
    p_tr.add_argument("--actor", required=True)
    p_tr.add_argument("--reason", required=True)

    p_app = sub.add_parser("approve", help="Approve a PENDING_APPROVAL recommendation.")
    p_app.add_argument("plan", help="plan_id or JSON path.")
    p_app.add_argument("recommendation_id", help="Target recommendation_id.")
    p_app.add_argument("--approver-id", required=True)
    p_app.add_argument("--role", required=True)
    p_app.add_argument("--reason", required=True)

    p_rej = sub.add_parser("reject", help="Reject a PENDING_APPROVAL recommendation.")
    p_rej.add_argument("plan", help="plan_id or JSON path.")
    p_rej.add_argument("recommendation_id", help="Target recommendation_id.")
    p_rej.add_argument("--approver-id", required=True)
    p_rej.add_argument("--role", required=True)
    p_rej.add_argument("--reason", required=True)

    p_dry = sub.add_parser("dry-run", help="Execute offline dry-run on an APPROVED recommendation.")
    p_dry.add_argument("plan", help="plan_id or JSON path.")
    p_dry.add_argument("recommendation_id", help="Target recommendation_id.")
    p_dry.add_argument("--actor", default="system:dry_run_validator")

    p_val = sub.add_parser("validate", help="Validate a remediation plan JSON schema.")
    p_val.add_argument("plan", help="plan_id or JSON path.")

    p_cmp = sub.add_parser("compare", help="Compare two remediation plans.")
    p_cmp.add_argument("plan_1", help="First plan_id or JSON path.")
    p_cmp.add_argument("plan_2", help="Second plan_id or JSON path.")

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    manager = RemediationReportManager(output_root=args.output_root)

    try:
        if args.command == "recommend":
            recommender = RemediationRecommender()
            plan = recommender.recommend_from_investigation(
                args.investigation, plan_id=args.plan_id
            )
            jpath, mpath = manager.save_plan(plan)
            print(
                json.dumps(
                    {
                        "plan_id": plan.plan_id,
                        "recommendation_count": plan.recommendation_count,
                        "skipped_count": len(plan.skipped_insufficient_evidence),
                        "execution_enabled": plan.execution_enabled,
                        "json_path": str(jpath),
                        "md_path": str(mpath),
                    },
                    indent=2,
                )
            )
            return 0

        if args.command == "list":
            print(json.dumps(manager.list_reports(), indent=2))
            return 0

        if args.command == "show":
            print(json.dumps(manager.load_report(args.plan), indent=2))
            return 0

        if args.command == "transition":
            plan = manager.load_plan_object(args.plan)
            rec = _find_rec(plan.recommendations, args.recommendation_id)
            transition_status(
                rec,
                ActionStatus(args.new_status),
                actor=args.actor,
                reason=args.reason,
            )
            jpath, _ = manager.save_plan(plan)
            print(
                json.dumps(
                    {
                        "plan_id": plan.plan_id,
                        "recommendation_id": rec.recommendation_id,
                        "status": rec.status.value,
                        "json_path": str(jpath),
                    },
                    indent=2,
                )
            )
            return 0

        if args.command in ("approve", "reject"):
            plan = manager.load_plan_object(args.plan)
            rec = _find_rec(plan.recommendations, args.recommendation_id)
            decision = "APPROVED" if args.command == "approve" else "REJECTED"
            apply_approval(
                rec,
                approver_id=args.approver_id,
                approver_role=args.role,
                decision=decision,
                reason=args.reason,
            )
            jpath, _ = manager.save_plan(plan)
            print(
                json.dumps(
                    {
                        "plan_id": plan.plan_id,
                        "recommendation_id": rec.recommendation_id,
                        "decision": decision,
                        "status": rec.status.value,
                        "json_path": str(jpath),
                    },
                    indent=2,
                )
            )
            return 0

        if args.command == "dry-run":
            plan = manager.load_plan_object(args.plan)
            rec = _find_rec(plan.recommendations, args.recommendation_id)
            result = execute_dry_run(rec, actor=args.actor)
            jpath, _ = manager.save_plan(plan)
            print(
                json.dumps(
                    {
                        "plan_id": plan.plan_id,
                        "recommendation_id": rec.recommendation_id,
                        "status": rec.status.value,
                        "data_modified": result.data_modified,
                        "execution_enabled": result.execution_enabled,
                        "json_path": str(jpath),
                    },
                    indent=2,
                )
            )
            return 0

        if args.command == "validate":
            data = manager.load_report(args.plan)
            print(
                json.dumps(
                    {
                        "valid": True,
                        "plan_id": data["plan_id"],
                        "recommendation_count": data["recommendation_count"],
                    },
                    indent=2,
                )
            )
            return 0

        if args.command == "compare":
            r1 = manager.load_report(args.plan_1)
            r2 = manager.load_report(args.plan_2)
            print(json.dumps(manager.compare_reports(r1, r2), indent=2))
            return 0

    except RemediationError as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 1

    return 2


if __name__ == "__main__":
    raise SystemExit(main())

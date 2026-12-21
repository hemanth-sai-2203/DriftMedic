"""Deterministic JSON & Markdown report manager for Phase 14 remediation plans."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from analytics.fault_injection.isolation import REPO_ROOT
from analytics.fault_injection.manifests import write_deterministic_json
from analytics.remediation.models import (
    ActionStatus,
    ApprovalRecord,
    DryRunResult,
    Recommendation,
    RemediationError,
    RemediationPlanReport,
    RiskAssessment,
    RiskLevel,
)

DEFAULT_REMEDIATION_OUTPUT_ROOT = REPO_ROOT / "data" / "processed" / "remediation_plans"


def render_markdown_plan(report: RemediationPlanReport) -> str:
    lines: list[str] = [
        f"# DriftMedic — Controlled Remediation Plan (`{report.plan_id}`)",
        "",
        f"- **Source Evaluation ID:** `{report.source_evaluation_id}`",
        f"- **Source Investigation ID:** `{report.source_investigation_id}`",
        f"- **Dataset Fingerprint:** `{report.dataset_fingerprint}`",
        f"- **Calibration Fingerprint:** `{report.calibration_fingerprint}`",
        f"- **Engine Version:** `{report.engine_version}`",
        f"- **Execution Enabled:** `{report.execution_enabled}` (dry-run only)",
        f"- **Recommendations Generated:** `{report.recommendation_count}`",
        f"- **Skipped (Insufficient Evidence):** `{len(report.skipped_insufficient_evidence)}`",
        "",
    ]
    if not report.recommendations:
        lines.append("No remediation recommendations generated.")
        lines.append("")
    else:
        for rec in report.recommendations:
            lines.extend(
                [
                    f"## {rec.recommendation_id}: `{rec.action_id}`",
                    "",
                    f"- **Status:** `{rec.status.value}`",
                    f"- **Monitor / Metric:** `{rec.monitor_id}` / `{rec.metric_name}`",
                    f"- **Source Explanation:** `{rec.source_explanation_id}`",
                    f"- **Risk Level:** `{rec.risk_assessment.risk_level.value}` "
                    f"(auto-approval allowed: `{rec.risk_assessment.auto_approval_allowed}`)",
                    f"- **Required Authorization:** `{', '.join(rec.risk_assessment.required_authorization)}`",
                    f"- **Rationale:** {rec.rationale}",
                    f"- **Limitations:** {rec.limitations}",
                    "",
                    "### Evidence Summary",
                ]
            )
            for item in rec.evidence_summary:
                lines.append(f"- {item}")
            if rec.approval_history:
                lines.extend(["", "### Approval History"])
                for ap in rec.approval_history:
                    lines.append(
                        f"- `{ap.decision}` by `{ap.approver_id}` (`{ap.approver_role}`) "
                        f"at `{ap.timestamp_utc}`: {ap.reason}"
                    )
            if rec.dry_run_result is not None:
                lines.extend(
                    [
                        "",
                        "### Dry-Run Result",
                        f"- **Preconditions Passed:** `{rec.dry_run_result.preconditions_passed}`",
                        f"- **Intended Target:** `{rec.dry_run_result.intended_target}`",
                        f"- **Data Modified:** `{rec.dry_run_result.data_modified}`",
                        f"- **Execution Enabled:** `{rec.dry_run_result.execution_enabled}`",
                        f"- **Notes:** {rec.dry_run_result.notes}",
                    ]
                )
            lines.append("")

    if report.skipped_insufficient_evidence:
        lines.extend(["## Skipped Explanations (Insufficient Evidence)", ""])
        for skip in report.skipped_insufficient_evidence:
            lines.append(
                f"- `{skip.get('explanation_id')}` (`{skip.get('monitor_id')}`): {skip.get('reason')}"
            )
        lines.append("")
    return "\n".join(lines)


def plan_from_dict(data: dict[str, Any]) -> RemediationPlanReport:
    """Rehydrate a RemediationPlanReport dataclass from validated JSON dict."""
    RemediationReportManager.validate_schema(data)
    recs: list[Recommendation] = []
    for r in data["recommendations"]:
        ra = r["risk_assessment"]
        risk = RiskAssessment(
            risk_level=RiskLevel(ra["risk_level"]),
            downstream_effects=list(ra["downstream_effects"]),
            data_integrity_implications=ra["data_integrity_implications"],
            required_authorization=list(ra["required_authorization"]),
            rollback_possible=bool(ra["rollback_possible"]),
            manual_investigation_preferred=bool(ra["manual_investigation_preferred"]),
            auto_approval_allowed=bool(ra["auto_approval_allowed"]),
        )
        approvals = [ApprovalRecord(**a) for a in r.get("approval_history", [])]
        dr_raw = r.get("dry_run_result")
        dry_run = DryRunResult(**dr_raw) if dr_raw else None
        recs.append(
            Recommendation(
                recommendation_id=r["recommendation_id"],
                source_anomaly_id=r.get("source_anomaly_id"),
                source_explanation_id=r["source_explanation_id"],
                monitor_id=r["monitor_id"],
                metric_name=r["metric_name"],
                action_id=r["action_id"],
                action_title=r["action_title"],
                status=ActionStatus(r["status"]),
                risk_assessment=risk,
                rationale=r["rationale"],
                evidence_summary=list(r["evidence_summary"]),
                limitations=r["limitations"],
                approval_history=approvals,
                dry_run_result=dry_run,
                failure_or_rejection_reason=r.get("failure_or_rejection_reason"),
                status_history=list(r.get("status_history", [])),
            )
        )
    return RemediationPlanReport(
        plan_id=data["plan_id"],
        source_evaluation_id=data["source_evaluation_id"],
        source_investigation_id=data["source_investigation_id"],
        dataset_fingerprint=data["dataset_fingerprint"],
        calibration_fingerprint=data["calibration_fingerprint"],
        engine_version=data["engine_version"],
        execution_enabled=bool(data["execution_enabled"]),
        started_at_utc=data["started_at_utc"],
        completed_at_utc=data["completed_at_utc"],
        recommendation_count=int(data["recommendation_count"]),
        skipped_insufficient_evidence=list(data["skipped_insufficient_evidence"]),
        recommendations=recs,
    )


class RemediationReportManager:
    def __init__(self, output_root: Path = DEFAULT_REMEDIATION_OUTPUT_ROOT) -> None:
        self.output_root = Path(output_root)

    def json_path_for(self, plan_id: str) -> Path:
        return self.output_root / f"{plan_id}.json"

    def md_path_for(self, plan_id: str) -> Path:
        return self.output_root / f"{plan_id}.md"

    def save_plan(self, report: RemediationPlanReport) -> tuple[Path, Path]:
        self.output_root.mkdir(parents=True, exist_ok=True)
        jpath = self.json_path_for(report.plan_id)
        mpath = self.md_path_for(report.plan_id)
        write_deterministic_json(jpath, report.to_dict())
        mpath.write_text(render_markdown_plan(report), encoding="utf-8")
        return jpath.resolve(), mpath.resolve()

    def load_report(self, plan_id_or_path: str | Path) -> dict[str, Any]:
        p = Path(plan_id_or_path)
        if not p.is_file():
            p = self.json_path_for(str(plan_id_or_path))
        if not p.is_file():
            raise RemediationError(f"Remediation plan not found: '{plan_id_or_path}'.")
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            raise RemediationError(f"Malformed remediation plan JSON '{p}': {exc}") from exc
        self.validate_schema(data)
        return data

    def load_plan_object(self, plan_id_or_path: str | Path) -> RemediationPlanReport:
        return plan_from_dict(self.load_report(plan_id_or_path))

    def list_reports(self) -> list[dict[str, Any]]:
        if not self.output_root.is_dir():
            return []
        items: list[dict[str, Any]] = []
        for p in sorted(self.output_root.glob("*.json")):
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                continue
            if "plan_id" not in data:
                continue
            items.append(
                {
                    "plan_id": data["plan_id"],
                    "source_investigation_id": data.get("source_investigation_id"),
                    "recommendation_count": data.get("recommendation_count"),
                    "execution_enabled": data.get("execution_enabled"),
                    "path": str(p.resolve()),
                }
            )
        return items

    @staticmethod
    def validate_schema(data: dict[str, Any]) -> None:
        required = (
            "plan_id",
            "source_evaluation_id",
            "source_investigation_id",
            "dataset_fingerprint",
            "calibration_fingerprint",
            "engine_version",
            "execution_enabled",
            "started_at_utc",
            "completed_at_utc",
            "recommendation_count",
            "skipped_insufficient_evidence",
            "recommendations",
        )
        missing = [k for k in required if k not in data]
        if missing:
            raise RemediationError(f"Remediation plan missing required fields: {missing}")

    @staticmethod
    def compare_reports(r1: dict[str, Any], r2: dict[str, Any]) -> dict[str, Any]:
        checks = {
            "same_dataset_fingerprint": r1["dataset_fingerprint"] == r2["dataset_fingerprint"],
            "same_calibration_fingerprint": r1["calibration_fingerprint"] == r2["calibration_fingerprint"],
            "same_execution_enabled": r1["execution_enabled"] == r2["execution_enabled"],
            "same_recommendation_count": r1["recommendation_count"] == r2["recommendation_count"],
            "same_skipped": r1["skipped_insufficient_evidence"] == r2["skipped_insufficient_evidence"],
            "same_action_ids": [x["action_id"] for x in r1["recommendations"]]
            == [x["action_id"] for x in r2["recommendations"]],
            "same_statuses": [x["status"] for x in r1["recommendations"]]
            == [x["status"] for x in r2["recommendations"]],
        }
        return {
            "plan_id_1": r1["plan_id"],
            "plan_id_2": r2["plan_id"],
            "equivalent": all(checks.values()),
            "checks": checks,
        }

"""Deterministic remediation recommender consuming Phase 13 investigation reports."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from analytics.remediation.catalogue import action_for_monitor
from analytics.remediation.models import (
    ACTION_EXECUTION_ENABLED,
    REMEDIATION_ENGINE_VERSION,
    ActionStatus,
    Recommendation,
    RemediationError,
    RemediationPlanReport,
)
from analytics.remediation.risk import assess_action_risk
from analytics.root_cause.reports import RootCauseReportManager


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _deterministic_plan_id(source_investigation_id: str, dataset_fingerprint: str) -> str:
    digest = hashlib.sha256(
        f"{source_investigation_id}:{dataset_fingerprint}:{REMEDIATION_ENGINE_VERSION}".encode("utf-8")
    ).hexdigest()[:12]
    return f"plan_{source_investigation_id}_{digest}"


def _deterministic_rec_id(explanation_id: str, action_id: str) -> str:
    digest = hashlib.sha256(f"{explanation_id}:{action_id}".encode("utf-8")).hexdigest()[:10]
    return f"rec_{explanation_id}_{digest}"


class RemediationRecommender:
    """Maps Phase 13 explanations to safe, non-auto-approved remediation proposals."""

    def __init__(self, rca_manager: RootCauseReportManager | None = None) -> None:
        self.rca_manager = rca_manager or RootCauseReportManager()

    def recommend_from_investigation(
        self,
        investigation_or_path: dict[str, Any] | str | Path,
        *,
        plan_id: str | None = None,
    ) -> RemediationPlanReport:
        started_at = _utc_now()
        if isinstance(investigation_or_path, dict):
            data = investigation_or_path
            RootCauseReportManager.validate_schema(data)
        else:
            p = Path(investigation_or_path)
            if p.is_file():
                try:
                    data = json.loads(p.read_text(encoding="utf-8"))
                except (json.JSONDecodeError, OSError) as exc:
                    raise RemediationError(f"Malformed investigation JSON '{p}': {exc}") from exc
                RootCauseReportManager.validate_schema(data)
            else:
                data = self.rca_manager.load_report(str(investigation_or_path))

        source_inv_id = data["investigation_id"]
        source_eval_id = data["source_evaluation_id"]
        ds_fp = data["dataset_fingerprint"]
        cal_fp = data["calibration_fingerprint"]
        resolved_plan_id = plan_id or _deterministic_plan_id(source_inv_id, ds_fp)

        recommendations: list[Recommendation] = []
        skipped: list[dict[str, Any]] = []

        for exp in data.get("explanations", []):
            exp_id = str(exp.get("explanation_id", ""))
            monitor_id = str(exp.get("monitor_id", ""))
            metric_name = str(exp.get("metric_name", ""))
            status = str(exp.get("status", ""))
            severity = str(exp.get("severity", "INFO"))
            certainty = str(exp.get("certainty_level", ""))
            evidence_items = exp.get("directly_observed_evidence") or []

            # Skip when supporting evidence is insufficient or unverified
            if status == "INSUFFICIENT_DATA":
                skipped.append(
                    {
                        "explanation_id": exp_id,
                        "monitor_id": monitor_id,
                        "metric_name": metric_name,
                        "reason": "Source explanation has status INSUFFICIENT_DATA.",
                    }
                )
                continue
            if certainty == "UNKNOWN_OR_UNVERIFIED":
                skipped.append(
                    {
                        "explanation_id": exp_id,
                        "monitor_id": monitor_id,
                        "metric_name": metric_name,
                        "reason": "Source explanation certainty_level is UNKNOWN_OR_UNVERIFIED.",
                    }
                )
                continue
            if not evidence_items:
                skipped.append(
                    {
                        "explanation_id": exp_id,
                        "monitor_id": monitor_id,
                        "metric_name": metric_name,
                        "reason": "No directly_observed_evidence items present in Phase 13 explanation.",
                    }
                )
                continue

            action = action_for_monitor(monitor_id)
            if action is None:
                skipped.append(
                    {
                        "explanation_id": exp_id,
                        "monitor_id": monitor_id,
                        "metric_name": metric_name,
                        "reason": f"No safe remediation action registered for monitor '{monitor_id}'.",
                    }
                )
                continue

            risk = assess_action_risk(action, severity)
            evidence_summary = [
                str(item["fact"]) if isinstance(item, dict) and "fact" in item else str(item)
                for item in evidence_items
            ]
            lineage_notes = (exp.get("lineage") or {}).get("unavailable_segments") or []
            limitations = action.limitations
            if lineage_notes:
                limitations = f"{limitations} Unavailable lineage: {'; '.join(lineage_notes)}."

            rec = Recommendation(
                recommendation_id=_deterministic_rec_id(exp_id, action.action_id),
                source_anomaly_id=exp.get("anomaly_id"),
                source_explanation_id=exp_id,
                monitor_id=monitor_id,
                metric_name=metric_name,
                action_id=action.action_id,
                action_title=action.title,
                status=ActionStatus.PROPOSED,
                risk_assessment=risk,
                rationale=(
                    f"Flagged by {monitor_id} ({metric_name}, severity={severity}, "
                    f"certainty={certainty}). Proposed safe action '{action.action_id}' "
                    f"targeting {action.target_component}. Explicit human approval required."
                ),
                evidence_summary=evidence_summary,
                limitations=limitations,
                status_history=[
                    {
                        "from_status": None,
                        "to_status": ActionStatus.PROPOSED.value,
                        "actor": "system:remediation_recommender",
                        "reason": "Initial proposal generated from Phase 13 investigation.",
                        "timestamp_utc": started_at,
                    }
                ],
            )
            recommendations.append(rec)

        return RemediationPlanReport(
            plan_id=resolved_plan_id,
            source_evaluation_id=source_eval_id,
            source_investigation_id=source_inv_id,
            dataset_fingerprint=ds_fp,
            calibration_fingerprint=cal_fp,
            engine_version=REMEDIATION_ENGINE_VERSION,
            execution_enabled=ACTION_EXECUTION_ENABLED,
            started_at_utc=started_at,
            completed_at_utc=_utc_now(),
            recommendation_count=len(recommendations),
            skipped_insufficient_evidence=skipped,
            recommendations=recommendations,
        )

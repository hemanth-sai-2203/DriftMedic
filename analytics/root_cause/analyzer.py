"""RootCauseAnalyzer consuming Phase 12 EvaluationSummary JSON or dicts offline."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from analytics.anomaly_detection.reports import AnomalyReportManager
from analytics.fault_injection.manifests import utc_now_iso
from analytics.root_cause.explainer import explain_anomaly
from analytics.root_cause.models import InvestigationReport, RootCauseEngineError
from analytics.root_cause.reports import DEFAULT_RCA_OUTPUT_ROOT, RootCauseReportManager

ROOT_CAUSE_ENGINE_VERSION = "1.0.0"


def _gen_id() -> str:
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"rca_{ts}_{uuid.uuid4().hex[:8]}"


class RootCauseAnalyzer:
    """Produces deterministic, non-speculative root-cause & lineage reports."""

    def __init__(self, *, output_root: Path = DEFAULT_RCA_OUTPUT_ROOT) -> None:
        self.reports = RootCauseReportManager(output_root)

    def analyze_dict(
        self,
        phase12_report: dict[str, Any],
        *,
        investigation_id: str | None = None,
    ) -> tuple[InvestigationReport, Path, Path]:
        started = utc_now_iso()
        iid = investigation_id or _gen_id()

        monitor_by_key: dict[tuple[str, str], dict[str, Any]] = {}
        for m in phase12_report.get("monitor_results", []):
            monitor_by_key[(m["monitor_id"], m["metric_name"])] = m

        explanations = []
        for idx, anom in enumerate(phase12_report.get("anomalies", []), start=1):
            mo = monitor_by_key.get((anom["monitor_id"], anom["metric_name"]))
            explanations.append(explain_anomaly(anomaly=anom, monitor_obs=mo, index=idx))

        insufficient_notes = [
            f"Monitor '{item.get('monitor_id')}' ({item.get('metric_name')}) reported INSUFFICIENT_DATA "
            f"(sample={item.get('sample_size')}, min={item.get('minimum_sample_size')})."
            for item in phase12_report.get("insufficient_data", [])
        ]

        report = InvestigationReport(
            investigation_id=iid,
            source_evaluation_id=phase12_report["evaluation_id"],
            dataset_fingerprint=phase12_report["dataset_fingerprint"],
            calibration_fingerprint=phase12_report["calibration_fingerprint"],
            engine_version=ROOT_CAUSE_ENGINE_VERSION,
            started_at_utc=started,
            completed_at_utc=utc_now_iso(),
            source_overall_status=phase12_report["overall_status"],
            explanation_count=len(explanations),
            explanations=explanations,
            insufficient_data_notes=insufficient_notes,
            provenance={"source_provenance": phase12_report.get("provenance", {})},
        )
        jpath, mpath = self.reports.write_reports(report)
        return report, jpath, mpath

    def analyze_report_file(
        self,
        phase12_report_path: str | Path,
        *,
        investigation_id: str | None = None,
    ) -> tuple[InvestigationReport, Path, Path]:
        try:
            data = AnomalyReportManager().load_report(phase12_report_path)
        except Exception as exc:
            raise RootCauseEngineError(f"Failed loading Phase 12 report '{phase12_report_path}': {exc}") from exc
        return self.analyze_dict(data, investigation_id=investigation_id)

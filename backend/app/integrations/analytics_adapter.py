"""Adapter invoking the actual Official Phase 13/14 analytics engines."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from analytics.lineage.graph import build_project_lineage
from analytics.root_cause.rca_engine import DeterministicRCAEngine, DeterministicRCAReport
from backend.app.models.incident import IncidentEvidence


def run_deterministic_rca(
    *,
    incident_id: str,
    evidence_items: list[IncidentEvidence],
    dbt_project_dir: str | Path | None = None,
) -> DeterministicRCAReport:
    """Reassemble stored Phase 11/12 evidence and invoke Phase 14 DeterministicRCAEngine."""
    dq_rules: list[dict[str, Any]] = []
    anomalies: list[dict[str, Any]] = []
    monitor_results: list[dict[str, Any]] = []

    for item in evidence_items:
        if item.evidence_source == "phase11_dq":
            payload = dict(item.payload)
            if not payload.get("explanation") and payload.get("message"):
                payload["explanation"] = str(payload["message"])
            dq_rules.append(payload)
        elif item.evidence_source == "phase12_anomaly":
            payload = dict(item.payload)
            if not payload.get("explanation") and payload.get("message"):
                payload["explanation"] = str(payload["message"])
            if item.evidence_type == "monitor_result":
                monitor_results.append(payload)
            else:
                anomalies.append(payload)

    dq_report = {"rule_results": dq_rules} if dq_rules else None
    anomaly_report = (
        {"anomalies": anomalies, "monitor_results": monitor_results}
        if (anomalies or monitor_results)
        else None
    )

    lineage_graph = None
    if dbt_project_dir:
        p = Path(dbt_project_dir)
        if (p / "dbt_project.yml").is_file():
            lineage_graph = build_project_lineage(p)

    return DeterministicRCAEngine().analyze(
        incident_id=incident_id,
        dq_report=dq_report,
        anomaly_report=anomaly_report,
        lineage_graph=lineage_graph,
    )

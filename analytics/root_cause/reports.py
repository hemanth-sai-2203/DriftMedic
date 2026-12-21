"""Deterministic JSON & Markdown report manager for Phase 13 investigations."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from analytics.fault_injection.isolation import REPO_ROOT
from analytics.fault_injection.manifests import write_deterministic_json
from analytics.root_cause.models import InvestigationReport, RootCauseEngineError

DEFAULT_RCA_OUTPUT_ROOT = REPO_ROOT / "data" / "processed" / "root_cause_reports"


def render_markdown_report(report: InvestigationReport) -> str:
    lines: list[str] = [
        f"# DriftMedic — Anomaly Root-Cause & Lineage Report (`{report.investigation_id}`)",
        "",
        f"- **Source Evaluation ID:** `{report.source_evaluation_id}`",
        f"- **Source Overall Status:** `{report.source_overall_status}`",
        f"- **Dataset Fingerprint:** `{report.dataset_fingerprint}`",
        f"- **Calibration Fingerprint:** `{report.calibration_fingerprint}`",
        f"- **Engine Version:** `{report.engine_version}`",
        f"- **Explanations Generated:** `{report.explanation_count}`",
        "",
    ]
    if not report.explanations:
        lines.append("No anomalies present in source Phase 12 evaluation; zero explanations generated.")
        lines.append("")
    else:
        for exp in report.explanations:
            lines.extend(
                [
                    f"## {exp.explanation_id}: `{exp.monitor_id}` / `{exp.metric_name}`",
                    "",
                    f"- **Status / Severity:** `{exp.status}` / `{exp.severity}`",
                    f"- **Certainty:** `{exp.certainty_level.value}`",
                    f"- **Evaluation Period:** `{exp.evaluation_period}` | **Baseline Period:** `{exp.baseline_period}`",
                    f"- **Summary:** {exp.summary}",
                    "",
                    "### Directly Observed Evidence",
                ]
            )
            for item in exp.directly_observed_evidence:
                lines.append(f"- {item['fact']}")
            lines.extend(["", "### Possible Contributing Factors (Non-Causal)"])
            for item in exp.possible_contributing_factors:
                lines.append(f"- {item}")
            lines.extend(["", "### Unknown / Unverified Causes"])
            for item in exp.unknown_or_unverified_causes:
                lines.append(f"- {item}")
            lines.extend(["", "### Lineage Chain"])
            chain = " → ".join(n.name for n in exp.lineage.nodes)
            lines.append(f"`{chain}`")
            if exp.lineage.unavailable_segments:
                lines.append("")
                for seg in exp.lineage.unavailable_segments:
                    lines.append(f"- **Unavailable segment:** {seg}")
            lines.append("")
    if report.insufficient_data_notes:
        lines.extend(["## Insufficient Data Notes", ""])
        for note in report.insufficient_data_notes:
            lines.append(f"- {note}")
        lines.append("")
    return "\n".join(lines)


class RootCauseReportManager:
    def __init__(self, output_root: Path = DEFAULT_RCA_OUTPUT_ROOT) -> None:
        self.output_root = Path(output_root)

    def json_path_for(self, investigation_id: str) -> Path:
        return self.output_root / f"{investigation_id}.json"

    def md_path_for(self, investigation_id: str) -> Path:
        return self.output_root / f"{investigation_id}.md"

    def write_reports(self, report: InvestigationReport) -> tuple[Path, Path]:
        self.output_root.mkdir(parents=True, exist_ok=True)
        jpath = self.json_path_for(report.investigation_id)
        mpath = self.md_path_for(report.investigation_id)
        write_deterministic_json(jpath, report.to_dict())
        mpath.write_text(render_markdown_report(report), encoding="utf-8")
        return jpath.resolve(), mpath.resolve()

    def load_report(self, investigation_id_or_path: str | Path) -> dict[str, Any]:
        p = Path(investigation_id_or_path)
        if not p.is_file():
            p = self.json_path_for(str(investigation_id_or_path))
        if not p.is_file():
            raise RootCauseEngineError(f"Investigation report not found: '{investigation_id_or_path}'.")
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            raise RootCauseEngineError(f"Malformed investigation JSON '{p}': {exc}") from exc
        self.validate_schema(data)
        return data

    def list_reports(self) -> list[dict[str, Any]]:
        if not self.output_root.is_dir():
            return []
        items: list[dict[str, Any]] = []
        for p in sorted(self.output_root.glob("*.json")):
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                continue
            if "investigation_id" not in data:
                continue
            items.append(
                {
                    "investigation_id": data["investigation_id"],
                    "source_evaluation_id": data.get("source_evaluation_id"),
                    "explanation_count": data.get("explanation_count"),
                    "path": str(p.resolve()),
                }
            )
        return items

    @staticmethod
    def validate_schema(data: dict[str, Any]) -> None:
        required = (
            "investigation_id",
            "source_evaluation_id",
            "dataset_fingerprint",
            "calibration_fingerprint",
            "engine_version",
            "started_at_utc",
            "completed_at_utc",
            "source_overall_status",
            "explanation_count",
            "explanations",
            "insufficient_data_notes",
        )
        missing = [k for k in required if k not in data]
        if missing:
            raise RootCauseEngineError(f"Investigation report missing required fields: {missing}")

    @staticmethod
    def compare_reports(r1: dict[str, Any], r2: dict[str, Any]) -> dict[str, Any]:
        checks = {
            "same_dataset_fingerprint": r1["dataset_fingerprint"] == r2["dataset_fingerprint"],
            "same_calibration_fingerprint": r1["calibration_fingerprint"] == r2["calibration_fingerprint"],
            "same_source_overall_status": r1["source_overall_status"] == r2["source_overall_status"],
            "same_explanation_count": r1["explanation_count"] == r2["explanation_count"],
            "same_explanations": r1["explanations"] == r2["explanations"],
        }
        return {
            "investigation_id_1": r1["investigation_id"],
            "investigation_id_2": r2["investigation_id"],
            "equivalent": all(checks.values()),
            "checks": checks,
        }

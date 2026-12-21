"""Deterministic JSON & Markdown report manager for Phase 12 anomaly evaluations."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from analytics.anomaly_detection.models import AnomalyEngineError, AnomalyStatus, EvaluationSummary
from analytics.fault_injection.isolation import REPO_ROOT, sha256_file
from analytics.fault_injection.manifests import write_deterministic_json

DEFAULT_ANOMALY_OUTPUT_ROOT = REPO_ROOT / "data" / "processed" / "anomaly_evaluations"


def render_markdown_report(summary: EvaluationSummary) -> str:
    lines: list[str] = [
        f"# DriftMedic — Statistical Anomaly Detection Report (`{summary.evaluation_id}`)",
        "",
        f"- **Overall Status:** `{summary.overall_status.value}`",
        f"- **Detector Version:** `{summary.ruleset_or_detector_version}`",
        f"- **Dataset Fingerprint:** `{summary.dataset_fingerprint}`",
        f"- **Calibration Fingerprint:** `{summary.calibration_fingerprint}`",
        f"- **Started (UTC):** `{summary.started_at_utc}`",
        f"- **Completed (UTC):** `{summary.completed_at_utc}`",
        "",
        "## Monitor Observations",
        "",
        "| Monitor ID | Metric | Observed | Baseline | Score | Threshold | Status |",
        "|---|---|---|---|---|---|---|",
    ]
    for m in summary.monitor_results:
        lines.append(
            f"| `{m.monitor_id}` | `{m.metric_name}` | `{m.observed_value}` | `{m.baseline_value}` | "
            f"`{m.score}` | `{m.threshold}` | `{m.status.value}` |"
        )
    lines.extend(["", "## Anomalies", ""])
    if not summary.anomalies:
        lines.append("None detected.")
    else:
        for a in summary.anomalies:
            lines.append(f"- **`{a.monitor_id}` / `{a.metric_name}`** (`{a.severity.value}`, score=`{a.score}`): {a.explanation}")
    lines.append("")
    return "\n".join(lines)


class AnomalyReportManager:
    def __init__(self, output_root: Path = DEFAULT_ANOMALY_OUTPUT_ROOT) -> None:
        self.output_root = Path(output_root)

    def json_path_for(self, evaluation_id: str) -> Path:
        return self.output_root / f"{evaluation_id}.json"

    def md_path_for(self, evaluation_id: str) -> Path:
        return self.output_root / f"{evaluation_id}.md"

    def write_reports(self, summary: EvaluationSummary) -> tuple[Path, Path]:
        self.output_root.mkdir(parents=True, exist_ok=True)
        jpath = self.json_path_for(summary.evaluation_id)
        mpath = self.md_path_for(summary.evaluation_id)
        write_deterministic_json(jpath, summary.to_dict())
        mpath.write_text(render_markdown_report(summary), encoding="utf-8")
        return jpath.resolve(), mpath.resolve()

    def load_report(self, evaluation_id_or_path: str | Path) -> dict[str, Any]:
        p = Path(evaluation_id_or_path)
        if not p.is_file():
            p = self.json_path_for(str(evaluation_id_or_path))
        if not p.is_file():
            raise AnomalyEngineError(f"Anomaly report not found: '{evaluation_id_or_path}'.")
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            raise AnomalyEngineError(f"Malformed anomaly JSON '{p}': {exc}") from exc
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
            if "evaluation_id" not in data:
                continue
            items.append(
                {
                    "evaluation_id": data["evaluation_id"],
                    "overall_status": data.get("overall_status"),
                    "anomaly_count": len(data.get("anomalies", [])),
                    "path": str(p.resolve()),
                }
            )
        return items

    @staticmethod
    def validate_schema(data: dict[str, Any]) -> None:
        req = (
            "evaluation_id",
            "dataset_fingerprint",
            "calibration_fingerprint",
            "ruleset_or_detector_version",
            "started_at_utc",
            "completed_at_utc",
            "overall_status",
            "monitor_results",
            "anomalies",
            "insufficient_data",
            "informational_results",
            "evidence_artifacts",
        )
        missing = [k for k in req if k not in data]
        if missing:
            raise AnomalyEngineError(f"Anomaly report missing required fields: {missing}")
        if data["overall_status"] not in {s.value for s in AnomalyStatus}:
            raise AnomalyEngineError(f"Invalid overall_status: {data['overall_status']}")

    @staticmethod
    def compare_reports(r1: dict[str, Any], r2: dict[str, Any]) -> dict[str, Any]:
        checks = {
            "same_dataset_fingerprint": r1["dataset_fingerprint"] == r2["dataset_fingerprint"],
            "same_calibration_fingerprint": r1["calibration_fingerprint"] == r2["calibration_fingerprint"],
            "same_overall_status": r1["overall_status"] == r2["overall_status"],
            "same_monitor_results": r1["monitor_results"] == r2["monitor_results"],
            "same_anomaly_count": len(r1["anomalies"]) == len(r2["anomalies"]),
        }
        return {
            "evaluation_id_1": r1["evaluation_id"],
            "evaluation_id_2": r2["evaluation_id"],
            "equivalent": all(checks.values()),
            "checks": checks,
        }

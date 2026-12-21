"""Deterministic JSON & Markdown report manager for DQ evaluations."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from analytics.dq_engine.models import DQEngineError, DQStatus, EvaluationSummary, Severity
from analytics.fault_injection.isolation import REPO_ROOT, sha256_file
from analytics.fault_injection.manifests import write_deterministic_json

DEFAULT_EVALUATIONS_ROOT = REPO_ROOT / "data" / "processed" / "dq_evaluations"


def render_markdown_report(summary: EvaluationSummary) -> str:
    """Render a deterministic, human-readable Markdown DQ evaluation report."""
    lines: list[str] = [
        f"# DriftMedic — Deterministic DQ Evaluation Report (`{summary.evaluation_id}`)",
        "",
        f"- **Overall Status:** `{summary.overall_status.value}`",
        f"- **Engine Version:** `{summary.engine_version}`",
        f"- **Dataset Fingerprint:** `{summary.dataset_fingerprint}`",
        f"- **Ruleset Fingerprint:** `{summary.ruleset_fingerprint}`",
        f"- **Run ID:** `{summary.run_id or 'N/A (baseline/artifact)'}`",
        f"- **Started (UTC):** `{summary.started_at_utc}`",
        f"- **Completed (UTC):** `{summary.completed_at_utc}`",
        "",
        "## Findings Summary",
        "",
        f"- **Total Rules:** {summary.findings_summary['total_rules']}",
        f"- **PASS:** {summary.findings_summary['pass_count']} | **FAIL:** {summary.findings_summary['fail_count']} | "
        f"**INFORMATIONAL:** {summary.findings_summary['informational_count']} | **DEFERRED:** {summary.findings_summary['deferred_count']}",
        f"- **Deferred Groups:** {', '.join(summary.deferred_groups) if summary.deferred_groups else 'None'}",
        "",
        "## Rule Results",
        "",
        "| Rule ID | Group | Status | Severity | Observed | Expected | Explanation |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in summary.rule_results:
        lines.append(
            f"| `{r.rule_id}` | `{r.metric_group}` | `{r.status.value}` | `{r.severity.value}` | "
            f"`{r.observed_value}` | `{r.expected_value}` | {r.explanation} |"
        )
    lines.extend(["", "## Metrics (Groups 1–9)", "", "| Metric ID | Scope | Observed | Expected | Unit | Status |", "|---|---|---|---|---|---|"])
    for m in summary.metrics:
        lines.append(
            f"| `{m.metric_id}` | `{m.scope}` | `{m.observed_value}` | `{m.expected_value}` | "
            f"{m.unit} | `{m.status.value}` |"
        )
    lines.append("")
    return "\n".join(lines)


class ReportManager:
    """Writes, lists, loads, validates, and compares DQ evaluation reports."""

    def __init__(self, output_root: Path = DEFAULT_EVALUATIONS_ROOT) -> None:
        self.output_root = Path(output_root)

    def json_path_for(self, evaluation_id: str) -> Path:
        return self.output_root / f"{evaluation_id}.json"

    def md_path_for(self, evaluation_id: str) -> Path:
        return self.output_root / f"{evaluation_id}.md"

    def evidence_dir_for(self, evaluation_id: str) -> Path:
        return self.output_root / "evidence" / evaluation_id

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
            raise DQEngineError(f"Evaluation report not found for '{evaluation_id_or_path}'.")
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            raise DQEngineError(f"Malformed evaluation JSON '{p}': {exc}") from exc
        self.validate_report_schema(data)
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
            items.append(
                {
                    "evaluation_id": data.get("evaluation_id"),
                    "run_id": data.get("run_id"),
                    "overall_status": data.get("overall_status"),
                    "fail_count": data.get("findings_summary", {}).get("fail_count"),
                    "path": str(p.resolve()),
                }
            )
        return items

    @staticmethod
    def validate_report_schema(data: dict[str, Any]) -> None:
        required = (
            "evaluation_id",
            "dataset_fingerprint",
            "ruleset_fingerprint",
            "engine_version",
            "started_at_utc",
            "completed_at_utc",
            "overall_status",
            "metrics",
            "rule_results",
            "findings_summary",
            "deferred_groups",
            "informational_results",
            "evidence_artifacts",
        )
        missing = [k for k in required if k not in data]
        if missing:
            raise DQEngineError(f"Evaluation report missing required fields: {missing}")
        if data["overall_status"] not in {s.value for s in DQStatus}:
            raise DQEngineError(f"Invalid overall_status: {data['overall_status']}")
        for r in data["rule_results"]:
            if r.get("status") not in {s.value for s in DQStatus}:
                raise DQEngineError(f"Invalid rule status: {r.get('status')}")
            if r.get("severity") not in {s.value for s in Severity}:
                raise DQEngineError(f"Invalid rule severity: {r.get('severity')}")

    def validate_evidence_artifacts(self, data: dict[str, Any]) -> dict[str, Any]:
        checks: list[dict[str, Any]] = []
        all_ok = True
        for art in data.get("evidence_artifacts", []):
            p = Path(art["path"])
            if not p.is_file():
                all_ok = False
                checks.append({"filename": art["filename"], "present": False, "checksum_valid": False})
                continue
            ok = sha256_file(p) == art["sha256"]
            if not ok:
                all_ok = False
            checks.append({"filename": art["filename"], "present": True, "checksum_valid": ok})
        return {"valid": all_ok, "evidence_checks": checks}

    @staticmethod
    def compare_reports(r1: dict[str, Any], r2: dict[str, Any]) -> dict[str, Any]:
        checks = {
            "same_dataset_fingerprint": r1["dataset_fingerprint"] == r2["dataset_fingerprint"],
            "same_ruleset_fingerprint": r1["ruleset_fingerprint"] == r2["ruleset_fingerprint"],
            "same_engine_version": r1["engine_version"] == r2["engine_version"],
            "same_overall_status": r1["overall_status"] == r2["overall_status"],
            "same_metrics": r1["metrics"] == r2["metrics"],
            "same_rule_outcomes": [
                (x["rule_id"], x["status"], x["observed_value"], x["expected_value"])
                for x in r1["rule_results"]
            ]
            == [
                (x["rule_id"], x["status"], x["observed_value"], x["expected_value"])
                for x in r2["rule_results"]
            ],
            "same_findings_summary": r1["findings_summary"] == r2["findings_summary"],
        }
        return {
            "evaluation_id_1": r1["evaluation_id"],
            "evaluation_id_2": r2["evaluation_id"],
            "equivalent": all(checks.values()),
            "checks": checks,
            "metadata_differences": {
                "evaluation_id": (r1["evaluation_id"], r2["evaluation_id"]),
                "started_at_utc": (r1["started_at_utc"], r2["started_at_utc"]),
                "completed_at_utc": (r1["completed_at_utc"], r2["completed_at_utc"]),
            },
        }

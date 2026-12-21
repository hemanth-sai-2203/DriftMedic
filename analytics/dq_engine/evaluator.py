"""Deterministic DQ Evaluator orchestrating metrics, rules, evidence, and reports."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from analytics.dq_engine.adapters import (
    load_artifact_input,
    load_baseline_input,
    load_fault_run_input,
)
from analytics.dq_engine.inputs import verify_input_unchanged
from analytics.dq_engine.metrics import calculate_metrics
from analytics.dq_engine.models import (
    DQStatus,
    EvaluationInput,
    EvaluationSummary,
    RuleResult,
    Severity,
)
from analytics.dq_engine.reports import DEFAULT_EVALUATIONS_ROOT, ReportManager
from analytics.dq_engine.rules import evaluate_all_rules, ruleset_fingerprint
from analytics.fault_injection.isolation import DEFAULT_BASELINE_DIR, DEFAULT_FAULT_LAB_ROOT
from analytics.fault_injection.manifests import utc_now_iso

ENGINE_VERSION = "1.0.0"


def aggregate_overall_status(rule_results: list[RuleResult]) -> DQStatus:
    """Deterministic overall-status aggregation.

    - Any FAIL rule -> FAIL.
    - Else any PASS or INFORMATIONAL rule -> PASS (DEFERRED groups never fail a clean input).
    - Else any DEFERRED rule -> DEFERRED.
    - Else -> NOT_APPLICABLE.
    """
    statuses = {r.status for r in rule_results}
    if DQStatus.FAIL in statuses:
        return DQStatus.FAIL
    if DQStatus.PASS in statuses or DQStatus.INFORMATIONAL in statuses:
        return DQStatus.PASS
    if DQStatus.DEFERRED in statuses:
        return DQStatus.DEFERRED
    return DQStatus.NOT_APPLICABLE


def _generate_evaluation_id(prefix: str) -> str:
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"dq_{prefix}_{ts}_{uuid.uuid4().hex[:8]}"


class DQEvaluator:
    """Executes offline, read-only, deterministic DQ evaluations."""

    def __init__(
        self,
        *,
        output_root: Path = DEFAULT_EVALUATIONS_ROOT,
        baseline_dir: Path = DEFAULT_BASELINE_DIR,
        fault_lab_root: Path = DEFAULT_FAULT_LAB_ROOT,
    ) -> None:
        self.reports = ReportManager(output_root)
        self.baseline_dir = Path(baseline_dir)
        self.fault_lab_root = Path(fault_lab_root)

    def evaluate_input(
        self,
        eval_input: EvaluationInput,
        *,
        evaluation_id: str | None = None,
    ) -> tuple[EvaluationSummary, Path, Path]:
        started_at = utc_now_iso()
        eid = evaluation_id or _generate_evaluation_id(eval_input.input_kind)
        evidence_dir = self.reports.evidence_dir_for(eid)

        metrics, facts, ev_rows = calculate_metrics(eval_input)
        facts_with_ev = dict(facts)
        facts_with_ev["_evidence_rows"] = ev_rows

        rule_results, evidence_artifacts = evaluate_all_rules(
            facts=facts_with_ev,
            evidence_dir=evidence_dir,
        )
        integrity_check = verify_input_unchanged(eval_input)

        overall_status = aggregate_overall_status(rule_results)
        pass_count = sum(1 for r in rule_results if r.status == DQStatus.PASS)
        fail_count = sum(1 for r in rule_results if r.status == DQStatus.FAIL)
        info_count = sum(1 for r in rule_results if r.status == DQStatus.INFORMATIONAL)
        deferred_count = sum(1 for r in rule_results if r.status == DQStatus.DEFERRED)
        na_count = sum(1 for r in rule_results if r.status == DQStatus.NOT_APPLICABLE)

        failed_by_severity = {
            sev.value: sum(1 for r in rule_results if r.status == DQStatus.FAIL and r.severity == sev)
            for sev in Severity
        }
        deferred_groups = sorted({r.metric_group for r in rule_results if r.status == DQStatus.DEFERRED})
        informational_results = [r.to_dict() for r in rule_results if r.status == DQStatus.INFORMATIONAL]

        findings_summary = {
            "total_rules": len(rule_results),
            "pass_count": pass_count,
            "fail_count": fail_count,
            "informational_count": info_count,
            "deferred_count": deferred_count,
            "not_applicable_count": na_count,
            "failed_by_severity": failed_by_severity,
            "failed_rule_ids": [r.rule_id for r in rule_results if r.status == DQStatus.FAIL],
        }

        summary = EvaluationSummary(
            evaluation_id=eid,
            run_id=eval_input.run_id,
            dataset_fingerprint=eval_input.dataset_fingerprint,
            ruleset_fingerprint=ruleset_fingerprint(),
            engine_version=ENGINE_VERSION,
            started_at_utc=started_at,
            completed_at_utc=utc_now_iso(),
            overall_status=overall_status,
            metrics=metrics,
            rule_results=rule_results,
            findings_summary=findings_summary,
            deferred_groups=deferred_groups,
            informational_results=informational_results,
            evidence_artifacts=evidence_artifacts,
            provenance={
                "input_kind": eval_input.input_kind,
                "source_path": eval_input.source_path,
                "provenance_scenario_id": eval_input.provenance_scenario_id,
                "input_integrity": integrity_check,
            },
        )
        jpath, mpath = self.reports.write_reports(summary)
        return summary, jpath, mpath

    def evaluate_baseline(
        self, *, evaluation_id: str | None = None
    ) -> tuple[EvaluationSummary, Path, Path]:
        eval_input = load_baseline_input(self.baseline_dir)
        return self.evaluate_input(eval_input, evaluation_id=evaluation_id)

    def evaluate_run(
        self, run_id_or_path: str | Path, *, evaluation_id: str | None = None
    ) -> tuple[EvaluationSummary, Path, Path]:
        eval_input = load_fault_run_input(
            run_id_or_path,
            fault_lab_root=self.fault_lab_root,
            baseline_dir=self.baseline_dir,
        )
        return self.evaluate_input(eval_input, evaluation_id=evaluation_id)

    def evaluate_artifact(
        self, artifact_path: Path, *, evaluation_id: str | None = None
    ) -> tuple[EvaluationSummary, Path, Path]:
        eval_input = load_artifact_input(artifact_path, baseline_dir=self.baseline_dir)
        return self.evaluate_input(eval_input, evaluation_id=evaluation_id)

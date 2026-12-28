"""DemoRunService — executes allowlisted synthetic scenarios through real Phases 9–14 engines.

Design guarantees:
  - Uses ONLY the tracked compact synthetic fixture (264 rows, zero private data).
  - Never reads/writes data/raw or data/processed.
  - Never connects to Neon, PostgreSQL, Gemini, or GitHub.
  - Never creates persistent Incident rows or calls UnifiedExecutionOrchestrator.
  - Cleans up temporary evidence directories on both success and failure.
  - Never passes ground-truth labels or expected outcomes into DQ/anomaly/RCA engines.
"""

from __future__ import annotations

import copy
import tempfile
import time
import uuid
from collections import Counter
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from analytics.anomaly_detection.detectors import (
    evaluate_customer_null_rate_monitor,
    evaluate_distribution_monitors,
)
from analytics.anomaly_detection.models import AnomalyStatus
from analytics.dq_engine.models import DQStatus
from analytics.dq_engine.rules import evaluate_all_rules
from analytics.fault_injection.baseline import (
    classify_record,
    compute_valid_sale_kpis,
    load_classification_policy,
    to_decimal,
)
from analytics.fault_injection.catalogue import CatalogueManager
from analytics.fault_injection.fixtures.synthetic_demo import (
    SYNTHETIC_DATE,
    build_synthetic_demo_rows,
    synthetic_fixture_fingerprint,
)
from analytics.lineage.models import LineageProjectGraph
from analytics.root_cause.rca_engine import DeterministicRCAEngine
from backend.app.schemas.demo import (
    DemoMonitorFinding,
    DemoRCACandidate,
    DemoRuleFinding,
    DemoRunResult,
    DemoScenarioInfo,
)

# Explicit allowlist of Phase 9 scenarios justified for the compact synthetic fixture.
# Ground-truth expectations from fault_scenarios.yaml are NEVER exposed or passed to detectors.
ALLOWED_DEMO_SCENARIOS: dict[str, dict[str, Any]] = {
    "F01": {
        "short_description": (
            "Omits the expected daily source batch on a trading day to demonstrate "
            "missing-batch detection without fabricating zero-valued KPIs."
        ),
        "analytical_areas": ["Phase 11 DQ (Group 8)", "Phase 13 Lineage", "Phase 14 RCA"],
    },
    "F06": {
        "short_description": (
            "Injects unexpected NULL Customer ID values into previously populated "
            "VALID_SALE rows to test completeness rules and two-proportion z-test (M5)."
        ),
        "analytical_areas": [
            "Phase 11 DQ (Group 1)",
            "Phase 12 Statistical Monitor (M5)",
            "Phase 13 Lineage",
            "Phase 14 RCA",
        ],
    },
    "F08": {
        "short_description": (
            "Multiplies unit prices by 10x on a deterministic slice of VALID_SALE rows "
            "to trigger source-price reconciliation and PSI distribution monitors (M1/M3)."
        ),
        "analytical_areas": [
            "Phase 11 DQ (Group 5)",
            "Phase 12 Statistical Monitors (M1, M3)",
            "Phase 13 Lineage",
            "Phase 14 RCA",
        ],
    },
    "F10": {
        "short_description": (
            "Duplicates a deterministic subset of VALID_SALE rows (simulating SQL join "
            "fan-out) to trigger row-multiplication detection and M1 revenue shift."
        ),
        "analytical_areas": [
            "Phase 11 DQ (Group 8)",
            "Phase 12 Statistical Monitor (M1)",
            "Phase 13 Lineage",
            "Phase 14 RCA",
        ],
    },
    "F13": {
        "short_description": (
            "Reuses classify_record(..., invert_writeoff_precedence=True) on synthetic "
            "rows to simulate write-off classification precedence regression without modifying dbt SQL."
        ),
        "analytical_areas": ["Phase 11 DQ (Group 7)", "Phase 13 Lineage", "Phase 14 RCA"],
    },
    "C02": {
        "short_description": (
            "Clean control scenario containing legitimate C-prefix cancellations and "
            "non-C inventory adjustments to verify zero false-positive alerts."
        ),
        "analytical_areas": [
            "Phase 11 DQ Control Check",
            "Phase 12 Statistical Monitors (M1, M2, M3, M5)",
            "Phase 14 RCA (CLEAN check)",
        ],
    },
}

ALLOWED_DEMO_SCENARIO_IDS: frozenset[str] = frozenset(ALLOWED_DEMO_SCENARIOS.keys())


class UnsupportedScenarioError(ValueError):
    """Raised when a scenario_id is not in the explicit public allowlist."""


def _utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _new_demo_run_id() -> str:
    return f"demo_{uuid.uuid4().hex[:16]}"


def _enrich_rows(rows: list[dict[str, Any]], policy: Any, *, invert_writeoff: bool = False) -> list[dict[str, Any]]:
    enriched: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        rclass, sc_status, _ = classify_record(
            item,
            policy,
            invert_writeoff_precedence=invert_writeoff,
        )
        item["_record_class"] = rclass
        item["_stockcode_status"] = sc_status
        item["_event_date"] = str(item["InvoiceDate"])[:10]
        enriched.append(item)
    return enriched


def list_allowed_demo_scenarios(catalogue: CatalogueManager | None = None) -> list[DemoScenarioInfo]:
    """Return allowlisted scenario metadata derived from CatalogueManager (no ground truth)."""
    mgr = catalogue or CatalogueManager()
    items: list[DemoScenarioInfo] = []
    for sid, meta in ALLOWED_DEMO_SCENARIOS.items():
        sc = mgr.get(sid)
        items.append(
            DemoScenarioInfo(
                scenario_id=sc.scenario_id,
                name=sc.scenario_name,
                short_description=meta["short_description"],
                category=sc.fault_family,
                scenario_type=sc.scenario_type,  # type: ignore[arg-type]
                injection_layer=sc.injection_layer,
                remediation_mode=sc.remediation_mode,
                analytical_areas=list(meta["analytical_areas"]),
                availability_status="AVAILABLE",
            )
        )
    return items


class DemoRunService:
    """Executes allowlisted synthetic fault/control scenarios offline through Phases 9–14."""

    def __init__(self, *, catalogue: CatalogueManager | None = None) -> None:
        self.catalogue = catalogue or CatalogueManager()
        self.policy = load_classification_policy()
        self.rca_engine = DeterministicRCAEngine()

    def run_scenario(
        self,
        scenario_id: str,
        *,
        lineage_graph: LineageProjectGraph | None = None,
    ) -> DemoRunResult:
        normalized = scenario_id.strip().upper()
        if normalized not in ALLOWED_DEMO_SCENARIO_IDS:
            raise UnsupportedScenarioError(
                f"Scenario '{scenario_id}' is not enabled in the public Interactive Lab."
            )

        started_wall = _utc_iso()
        t0 = time.perf_counter()
        run_id = _new_demo_run_id()
        sc = self.catalogue.get(normalized)

        base_raw = build_synthetic_demo_rows()
        fixture_sha = synthetic_fixture_fingerprint(base_raw)
        base_enriched = _enrich_rows(base_raw, self.policy)
        base_valid_sales = [r for r in base_enriched if r["_record_class"] == "VALID_SALE"]
        base_kpis = compute_valid_sale_kpis(base_valid_sales)
        base_nulls = sum(1 for r in base_enriched if r.get("Customer ID") is None)
        base_class_counts = dict(Counter(r["_record_class"] for r in base_enriched))

        obs_enriched = copy.deepcopy(base_enriched)
        obs_valid_sales = [r for r in obs_enriched if r["_record_class"] == "VALID_SALE"]
        facts: dict[str, Any] = {}
        warnings: list[str] = []
        unsupported: list[str] = [
            "M4_WEEKDAY_ROBUST_KPI: INSUFFICIENT_DATA on single synthetic trading-day slice (requires >= 10 prior matching weekdays).",
            "GROUP_9_SIMULATED_FRESHNESS: DEFERRED (synthetic fixture carries no ingestion arrival SLA metadata).",
        ]

        if normalized == "F01":
            obs_enriched = [r for r in obs_enriched if r["_record_class"] != "VALID_SALE"]
            obs_valid_sales = []
            facts["simulated_batch_metadata"] = {
                "target_date": SYNTHETIC_DATE,
                "available_batch_count": 0,
                "expected_batch_count": 1,
                "is_expected_trading_day": True,
                "day_activity_status": "MISSING_BATCH",
            }
            warnings.append("Missing-batch omission leaves daily VALID_SALE KPIs NULL (never fabricated as 0).")

        elif normalized == "F06":
            mutated_rows: list[dict[str, Any]] = []
            for r in obs_enriched:
                if r["_record_class"] == "VALID_SALE" and r.get("Customer ID") is not None:
                    r["Customer ID"] = None
                    mutated_rows.append(
                        {"source_row_number": r["_source_row_number"], "invoice": r["Invoice"]}
                    )
                    if len(mutated_rows) >= 60:
                        break
            obs_valid_sales = [r for r in obs_enriched if r["_record_class"] == "VALID_SALE"]
            facts["mutated_customer_id_nulls"] = {"null_count": len(mutated_rows)}
            facts["_evidence_rows"] = {"customer_id_null_regression": mutated_rows}

        elif normalized == "F08":
            changed_rows: list[dict[str, Any]] = []
            for r in obs_enriched:
                if r["_record_class"] == "VALID_SALE":
                    orig = to_decimal(r["Price"])
                    assert orig is not None
                    scaled = (orig * Decimal("10")).quantize(Decimal("0.001"))
                    r["Price"] = str(scaled)
                    changed_rows.append(
                        {
                            "source_row_number": r["_source_row_number"],
                            "invoice": r["Invoice"],
                            "original_price": str(orig),
                            "observed_price": str(scaled),
                        }
                    )
                    if len(changed_rows) >= 120:
                        break
            obs_valid_sales = [r for r in obs_enriched if r["_record_class"] == "VALID_SALE"]
            facts["price_scale_drift"] = {"changed_price_count": len(changed_rows)}
            facts["_evidence_rows"] = {"price_scale_drift": changed_rows}

        elif normalized == "F10":
            duplicated = copy.deepcopy(obs_valid_sales[:100])
            unique_count = len(obs_valid_sales)
            obs_enriched.extend(duplicated)
            obs_valid_sales = [r for r in obs_enriched if r["_record_class"] == "VALID_SALE"]
            facts["join_fanout"] = {
                "unique_source_rows": unique_count,
                "output_rows": len(obs_valid_sales),
                "extra_rows": len(duplicated),
            }

        elif normalized == "F13":
            obs_enriched = _enrich_rows(base_raw, self.policy, invert_writeoff=True)
            obs_valid_sales = [r for r in obs_enriched if r["_record_class"] == "VALID_SALE"]
            affected = [
                {
                    "source_row_number": b["_source_row_number"],
                    "invoice": b["Invoice"],
                    "original_class": b["_record_class"],
                    "observed_class": o["_record_class"],
                }
                for b, o in zip(base_enriched, obs_enriched)
                if b["_record_class"] != o["_record_class"]
            ]
            facts["precedence_regression"] = {"affected_count": len(affected)}
            facts["_evidence_rows"] = {"precedence_regression": affected}
            warnings.append(
                "Simulated via classify_record(..., invert_writeoff_precedence=True); no dbt SQL files were modified."
            )

        elif normalized == "C02":
            cancellations = sum(1 for r in obs_enriched if r["_record_class"] == "CANCELLATION_RETURN")
            writeoffs = sum(1 for r in obs_enriched if r["_record_class"] == "INVENTORY_ADJUSTMENT")
            facts["control_verification_report"] = {
                "cancellation_return_count": cancellations,
                "inventory_adjustment_count": writeoffs,
            }

        obs_kpis = compute_valid_sale_kpis(obs_valid_sales) if obs_valid_sales else None
        obs_nulls = sum(1 for r in obs_enriched if r.get("Customer ID") is None)
        obs_class_counts = dict(Counter(r["_record_class"] for r in obs_enriched))

        # Execute Phase 11 deterministic DQ rules inside a guaranteed-cleanup temp dir.
        with tempfile.TemporaryDirectory(prefix="driftmedic_demo_") as tmp_dir:
            rule_results, _ = evaluate_all_rules(facts=facts, evidence_dir=Path(tmp_dir))

        dq_overall = (
            DQStatus.FAIL.value
            if any(r.status == DQStatus.FAIL for r in rule_results)
            else DQStatus.PASS.value
        )
        dq_report = {
            "rule_results": [r.to_dict() for r in rule_results],
        }

        # Execute Phase 12 statistical monitors (M1, M2, M3, M5).
        dist_obs, dist_anoms = evaluate_distribution_monitors(
            evaluation_id=run_id,
            baseline_sales=base_valid_sales,
            observed_sales=obs_valid_sales,
            observation_period=SYNTHETIC_DATE,
            baseline_period=f"synthetic_baseline_{SYNTHETIC_DATE}",
        )
        m5_obs, m5_anom = evaluate_customer_null_rate_monitor(
            evaluation_id=run_id,
            obs_nulls=obs_nulls,
            obs_total=len(obs_enriched),
            base_nulls=base_nulls,
            base_total=len(base_enriched),
            observation_period=SYNTHETIC_DATE,
            baseline_period=f"synthetic_baseline_{SYNTHETIC_DATE}",
        )
        all_monitor_obs = [*dist_obs, m5_obs]
        all_anomalies = [*dist_anoms, *([m5_anom] if m5_anom is not None else [])]

        anomaly_report = {
            "anomalies": [a.to_dict() for a in all_anomalies],
            "monitor_results": [m.to_dict() for m in all_monitor_obs],
        }

        # Execute Phase 14 Deterministic RCA fused with real Phase 13 SQLGlot lineage.
        rca_report = self.rca_engine.analyze(
            incident_id=run_id,
            dq_report=dq_report,
            anomaly_report=anomaly_report,
            lineage_graph=lineage_graph,
        )

        # Build lineage deep-links purely from actual RCA / blast-radius facts.
        lineage_links: list[dict[str, str]] = []
        seen_links: set[tuple[str, str]] = set()
        for c in rca_report.ranked_candidates:
            if c.relation and c.column and (c.relation, c.column) not in seen_links:
                seen_links.add((c.relation, c.column))
                lineage_links.append(
                    {
                        "relation": c.relation,
                        "column": c.column,
                        "href": f"/lineage?relation={c.relation}&column={c.column}",
                    }
                )

        # Map explanations onto monitor findings.
        anom_explain_by_mid = {a.monitor_id: a.explanation for a in all_anomalies}
        monitor_findings = [
            DemoMonitorFinding(
                monitor_id=m.monitor_id,
                monitor_name=m.monitor_name,
                metric_name=m.metric_name,
                status=m.status.value,
                observed_value=m.observed_value,
                baseline_value=m.baseline_value,
                deviation=m.deviation,
                score=m.score,
                score_type=m.score_type,
                threshold=m.threshold,
                sample_size=m.sample_size,
                min_required_sample_size=m.minimum_sample_size,
                explanation=anom_explain_by_mid.get(m.monitor_id)
                or (
                    "Insufficient sample size for this monitor on the synthetic slice."
                    if m.status == AnomalyStatus.INSUFFICIENT_DATA
                    else None
                ),
            )
            for m in all_monitor_obs
        ]

        duration_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        completed_wall = _utc_iso()

        return DemoRunResult(
            run_id=run_id,
            scenario_id=sc.scenario_id,
            scenario_name=sc.scenario_name,
            scenario_type=sc.scenario_type,  # type: ignore[arg-type]
            injection_layer=sc.injection_layer,
            execution_status="COMPLETED",
            started_at_utc=started_wall,
            completed_at_utc=completed_wall,
            duration_ms=duration_ms,
            data_provenance={
                "source_kind": "synthetic_fixture",
                "fixture_name": "analytics/fault_injection/fixtures/synthetic_demo.py",
                "fixture_sha256": fixture_sha,
                "baseline_row_count": len(base_raw),
                "contains_real_customer_data": False,
                "production_detection": False,
            },
            baseline_metrics={
                "total_rows": len(base_enriched),
                "valid_sale_rows": len(base_valid_sales),
                "customer_id_null_count": base_nulls,
                "customer_id_null_rate": round(base_nulls / len(base_enriched), 6),
                "record_class_counts": base_class_counts,
                "kpis": base_kpis,
            },
            observed_metrics={
                "total_rows": len(obs_enriched),
                "valid_sale_rows": len(obs_valid_sales),
                "customer_id_null_count": obs_nulls,
                "customer_id_null_rate": round(obs_nulls / len(obs_enriched), 6) if obs_enriched else None,
                "record_class_counts": obs_class_counts,
                "kpis": obs_kpis,
            },
            dq_overall_status=dq_overall,
            dq_rules=[
                DemoRuleFinding(
                    rule_id=r.rule_id,
                    metric_group=r.metric_group,
                    rule_name=r.rule_name,
                    status=r.status.value,
                    severity=r.severity.value,
                    observed_value=r.observed_value,
                    expected_value=r.expected_value,
                    comparison_operator=r.comparison_operator,
                    explanation=r.explanation,
                )
                for r in rule_results
            ],
            statistical_monitors=monitor_findings,
            rca_status=rca_report.analysis_status,
            rca_summary=rca_report.summary,
            rca_source_vs_transformation=rca_report.source_vs_transformation.value,
            rca_candidates=[
                DemoRCACandidate(
                    candidate_id=c.candidate_id,
                    title=c.title,
                    fault_origin=c.fault_origin.value,
                    score=c.score,
                    confidence=c.confidence.value,
                    relation=c.relation,
                    column=c.column,
                    supporting_evidence_ids=list(c.supporting_evidence_ids),
                    contradicting_evidence_ids=list(c.contradicting_evidence_ids),
                    lineage_summary=c.lineage_summary,
                    rationale=c.rationale,
                )
                for c in rca_report.ranked_candidates
            ],
            affected_models=list(rca_report.affected_models),
            affected_columns=list(rca_report.affected_columns),
            lineage_links=lineage_links,
            warnings=warnings,
            unsupported_or_deferred=unsupported,
        )

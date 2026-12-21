"""Evidence normalization adapters for Phase 11 DQ, Phase 12 Anomaly, and Phase 13 Lineage.

Preserves original source identifiers and provenance without fabricating missing
values. Never reads scenario IDs, fault labels, or ground-truth diagnoses.
"""

from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass
from typing import Any

from analytics.lineage.models import BlastRadiusResult, LineageProjectGraph


def _stable_id(prefix: str, key: str) -> str:
    return f"{prefix}_{hashlib.sha256(key.encode('utf-8')).hexdigest()[:10]}"


@dataclass(frozen=True)
class NormalizedEvidence:
    evidence_id: str
    phase: str  # "phase11_dq" | "phase12_anomaly" | "phase13_lineage"
    source_id: str  # original rule_id / anomaly_id / monitor_id / col_id
    category: str  # e.g. DQ group ID, monitor_id, or "LINEAGE_BLAST_RADIUS"
    metric_name: str | None
    relation: str | None
    column: str | None
    status: str  # "FAIL" | "PASS" | "ANOMALY" | "NORMAL" | "INSUFFICIENT_DATA" | "RESOLVED" | "UNRESOLVED"
    severity: str
    observed_value: Any
    expected_value: Any
    deviation: Any
    explanation: str
    resolution_status: str  # "VERIFIED" | "PARTIAL" | "UNRESOLVED" | "DEFERRED"
    limitations: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["limitations"] = list(self.limitations)
        return d


# Minimal deterministic mapping from Phase 11 DQ groups / Phase 12 monitors to
# warehouse column hints used purely for lineage correlation (NOT ground truth).
_DQ_GROUP_TO_COLUMN_HINT: dict[str, tuple[str, str]] = {
    "GROUP_1_COLUMN_NULL_RATES": ("raw.online_retail_ii", "customer_id"),
    "GROUP_2_EXACT_AND_OVERLAP_DUPLICATES": ("raw.online_retail_ii", "invoice"),
    "GROUP_3_REPEATED_INVOICE_STOCKCODE": ("raw.online_retail_ii", "stock_code"),
    "GROUP_4_INVALID_QUANTITY": ("raw.online_retail_ii", "quantity"),
    "GROUP_5_INVALID_PRICE": ("raw.online_retail_ii", "price"),
    "GROUP_6_INVALID_DATE_AND_ID_FORMATS": ("raw.online_retail_ii", "invoice_date"),
    "GROUP_7_SCHEMA_AND_INVOICE_CONSISTENCY": ("raw.online_retail_ii", "stock_code"),
    "GROUP_8_VOLUME_AND_MISSING_BATCH": ("raw.online_retail_ii", "batch_id"),
}

_MONITOR_TO_COLUMN_HINT: dict[str, tuple[str, str]] = {
    "M1_INVOICE_REVENUE_DISTRIBUTION": ("int_online_retail_ii__invoice_metrics", "invoice_merchandise_revenue"),
    "M2_QUANTITY_DISTRIBUTION": ("stg_online_retail_ii", "quantity"),
    "M3_UNIT_PRICE_DISTRIBUTION": ("stg_online_retail_ii", "price"),
    "M4_WEEKDAY_ROBUST_KPI": ("fct_daily_retail_kpis", "gross_merchandise_sales"),
    "M5_CUSTOMER_ID_NULL_RATE": ("stg_online_retail_ii", "customer_id"),
}


def normalize_phase11_findings(dq_report: dict[str, Any] | None) -> list[NormalizedEvidence]:
    """Normalize Phase 11 deterministic DQ rule_results without reading scenario IDs."""
    if not dq_report:
        return []
    out: list[NormalizedEvidence] = []
    for r in dq_report.get("rule_results") or []:
        rule_id = str(r.get("rule_id", "unknown_rule"))
        group_id = str(r.get("metric_group", ""))
        status = str(r.get("status", "INFORMATIONAL"))
        rel, col = _DQ_GROUP_TO_COLUMN_HINT.get(group_id, (None, None))
        res_status = "DEFERRED" if status == "DEFERRED" else "VERIFIED"
        ev_id = _stable_id("ev11", f"{rule_id}:{group_id}:{status}")
        out.append(
            NormalizedEvidence(
                evidence_id=ev_id,
                phase="phase11_dq",
                source_id=rule_id,
                category=group_id,
                metric_name=str(r.get("rule_name", rule_id)),
                relation=rel,
                column=col,
                status=status,
                severity=str(r.get("severity", "LOW")),
                observed_value=r.get("observed_value"),
                expected_value=r.get("expected_value"),
                deviation=None,
                explanation=str(r.get("explanation", "")),
                resolution_status=res_status,
            )
        )
    return sorted(out, key=lambda e: e.evidence_id)


def normalize_phase12_findings(anomaly_report: dict[str, Any] | None) -> list[NormalizedEvidence]:
    """Normalize Phase 12 statistical monitor observations & anomalies."""
    if not anomaly_report:
        return []
    out: list[NormalizedEvidence] = []
    seen_ids: set[str] = set()

    for a in anomaly_report.get("anomalies") or []:
        aid = str(a.get("anomaly_id", "unknown_anom"))
        mid = str(a.get("monitor_id", ""))
        metric = str(a.get("metric_name", ""))
        rel, col = _MONITOR_TO_COLUMN_HINT.get(mid, (None, None))
        ev_id = _stable_id("ev12", f"{aid}:{mid}:{metric}:ANOMALY")
        seen_ids.add(ev_id)
        lim = a.get("limitations")
        out.append(
            NormalizedEvidence(
                evidence_id=ev_id,
                phase="phase12_anomaly",
                source_id=aid,
                category=mid,
                metric_name=metric,
                relation=rel,
                column=col,
                status=str(a.get("status", "ANOMALY")),
                severity=str(a.get("severity", "MEDIUM")),
                observed_value=a.get("observed_value"),
                expected_value=a.get("baseline_value"),
                deviation=a.get("deviation"),
                explanation=str(a.get("explanation", "")),
                resolution_status="VERIFIED",
                limitations=(str(lim),) if lim else (),
            )
        )

    for m in anomaly_report.get("monitor_results") or []:
        st = str(m.get("status", ""))
        if st not in ("NORMAL", "INSUFFICIENT_DATA", "DEFERRED"):
            continue
        mid = str(m.get("monitor_id", ""))
        metric = str(m.get("metric_name", ""))
        rel, col = _MONITOR_TO_COLUMN_HINT.get(mid, (None, None))
        ev_id = _stable_id("ev12m", f"{mid}:{metric}:{st}")
        if ev_id in seen_ids:
            continue
        res_status = "DEFERRED" if st == "DEFERRED" else ("UNRESOLVED" if st == "INSUFFICIENT_DATA" else "VERIFIED")
        out.append(
            NormalizedEvidence(
                evidence_id=ev_id,
                phase="phase12_anomaly",
                source_id=mid,
                category=mid,
                metric_name=metric,
                relation=rel,
                column=col,
                status=st,
                severity="LOW",
                observed_value=m.get("observed_value"),
                expected_value=m.get("baseline_value"),
                deviation=m.get("deviation"),
                explanation=f"Monitor {mid} ({metric}) reported status {st}.",
                resolution_status=res_status,
            )
        )

    return sorted(out, key=lambda e: e.evidence_id)


def normalize_phase13_blast_radius(
    blast_results: list[BlastRadiusResult],
    graph: LineageProjectGraph | None = None,
) -> list[NormalizedEvidence]:
    """Normalize Phase 13 SQL-parsed blast-radius results into traceable evidence."""
    out: list[NormalizedEvidence] = []
    for br in blast_results:
        res_status = (
            "UNRESOLVED"
            if not br.found_in_graph
            else ("PARTIAL" if br.unresolved_limitations else "VERIFIED")
        )
        ev_id = _stable_id("ev13", f"{br.source_relation}.{br.source_column}")
        out.append(
            NormalizedEvidence(
                evidence_id=ev_id,
                phase="phase13_lineage",
                source_id=br.source_col_id,
                category="LINEAGE_BLAST_RADIUS",
                metric_name=None,
                relation=br.source_relation,
                column=br.source_column,
                status="RESOLVED" if br.found_in_graph else "UNRESOLVED",
                severity="INFO",
                observed_value={
                    "distinct_affected_models": br.distinct_affected_model_count,
                    "distinct_affected_columns": br.distinct_affected_column_count,
                },
                expected_value=None,
                deviation=None,
                explanation=(
                    f"SQLGlot lineage shows {br.source_relation}.{br.source_column} affects "
                    f"{br.distinct_affected_model_count} model(s) and "
                    f"{br.distinct_affected_column_count} distinct column(s)."
                ),
                resolution_status=res_status,
                limitations=br.unresolved_limitations,
            )
        )
    return sorted(out, key=lambda e: e.evidence_id)

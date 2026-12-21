"""Official Phase 14: Deterministic Root-Cause Analysis Engine.

Fuses Phase 11 deterministic DQ findings, Phase 12 statistical anomalies, and
Phase 13 SQLGlot column lineage / blast radius into reproducible, evidence-backed
facts and ranked root-cause hypotheses. Zero ground-truth leakage; zero LLM calls.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from analytics.lineage.blast_radius import calculate_blast_radius
from analytics.lineage.models import BlastRadiusResult, LineageProjectGraph
from analytics.root_cause.evidence_normalizer import (
    NormalizedEvidence,
    normalize_phase11_findings,
    normalize_phase12_findings,
    normalize_phase13_blast_radius,
)
from analytics.root_cause.ranking import (
    ConfidenceCategory,
    FaultOrigin,
    RootCauseCandidate,
    generate_and_rank_candidates,
)


@dataclass(frozen=True)
class DeterministicRCAReport:
    incident_id: str
    analysis_status: str  # "DIAGNOSED" | "INCONCLUSIVE" | "CLEAN"
    source_vs_transformation: FaultOrigin
    leading_candidate: RootCauseCandidate | None
    ranked_candidates: tuple[RootCauseCandidate, ...]
    observed_facts: tuple[NormalizedEvidence, ...]
    affected_models: tuple[str, ...]
    affected_columns: tuple[str, ...]
    overall_confidence: ConfidenceCategory
    diagnostics_and_limitations: tuple[str, ...]
    summary: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "incident_id": self.incident_id,
            "analysis_status": self.analysis_status,
            "source_vs_transformation": self.source_vs_transformation.value,
            "leading_candidate": self.leading_candidate.to_dict() if self.leading_candidate else None,
            "ranked_candidates": [c.to_dict() for c in self.ranked_candidates],
            "observed_facts": [f.to_dict() for f in self.observed_facts],
            "affected_models": list(self.affected_models),
            "affected_columns": list(self.affected_columns),
            "overall_confidence": self.overall_confidence.value,
            "diagnostics_and_limitations": list(self.diagnostics_and_limitations),
            "summary": self.summary,
        }


def render_rca_markdown(report: DeterministicRCAReport) -> str:
    lines = [
        f"# DriftMedic — Deterministic Root-Cause Report (`{report.incident_id}`)",
        "",
        f"- **Status:** `{report.analysis_status}`",
        f"- **Source vs Transformation:** `{report.source_vs_transformation.value}`",
        f"- **Overall Confidence:** `{report.overall_confidence.value}` *(heuristic, not calibrated probability)*",
        f"- **Summary:** {report.summary}",
        "",
        "## Ranked Hypotheses",
        "",
    ]
    if not report.ranked_candidates:
        lines.append("No root-cause candidates generated.")
    else:
        for c in report.ranked_candidates:
            lines.extend(
                [
                    f"### `{c.candidate_id}` — {c.title}",
                    f"- **Origin:** `{c.fault_origin.value}` | **Score:** `{c.score}` | **Confidence:** `{c.confidence.value}`",
                    f"- **Supporting Evidence:** `{', '.join(c.supporting_evidence_ids)}`",
                    f"- **Contradicting Evidence:** `{', '.join(c.contradicting_evidence_ids) or 'none'}`",
                    f"- **Lineage:** {c.lineage_summary}",
                    f"- **Rationale:** {c.rationale}",
                    "",
                ]
            )
    if report.diagnostics_and_limitations:
        lines.extend(["## Limitations & Diagnostics", ""])
        for note in report.diagnostics_and_limitations:
            lines.append(f"- {note}")
    lines.append("")
    return "\n".join(lines)


class DeterministicRCAEngine:
    """Fuses Phase 11 DQ, Phase 12 anomalies, and Phase 13 SQL lineage deterministically."""

    def analyze(
        self,
        *,
        incident_id: str,
        dq_report: dict[str, Any] | None = None,
        anomaly_report: dict[str, Any] | None = None,
        lineage_graph: LineageProjectGraph | None = None,
        blast_results: list[BlastRadiusResult] | None = None,
    ) -> DeterministicRCAReport:
        ev11 = normalize_phase11_findings(dq_report)
        ev12 = normalize_phase12_findings(anomaly_report)

        # Auto-derive blast radius from real Phase 13 graph for any implicated column
        resolved_blast: list[BlastRadiusResult] = list(blast_results or [])
        if lineage_graph is not None and not resolved_blast:
            seen_pairs: set[tuple[str, str]] = set()
            for e in (*ev11, *ev12):
                if e.status in ("FAIL", "ANOMALY") and e.relation and e.column:
                    pair = (e.relation, e.column)
                    if pair not in seen_pairs:
                        seen_pairs.add(pair)
                        resolved_blast.append(
                            calculate_blast_radius(lineage_graph, relation=e.relation, column=e.column)
                        )

        ev13 = normalize_phase13_blast_radius(resolved_blast, graph=lineage_graph)
        all_facts = tuple(sorted((*ev11, *ev12, *ev13), key=lambda e: e.evidence_id))

        candidates, overall_origin, rank_notes = generate_and_rank_candidates(list(all_facts))
        leading = candidates[0] if candidates else None

        affected_models = sorted(
            {m for br in resolved_blast for m in br.affected_models}
        )
        affected_columns = sorted(
            {c for br in resolved_blast for c in (*br.directly_affected_columns, *br.transitively_affected_columns)}
        )

        limitations = list(rank_notes)
        if dq_report is None:
            limitations.append("Phase 11 DQ report not supplied.")
        if anomaly_report is None:
            limitations.append("Phase 12 anomaly report not supplied.")
        if lineage_graph is None and not resolved_blast:
            limitations.append("Phase 13 SQL lineage graph not supplied.")

        if leading is None:
            status = "CLEAN"
            conf = ConfidenceCategory.INCONCLUSIVE
            summary = "No failing DQ rules or statistical anomalies detected across supplied evidence."
        elif leading.confidence == ConfidenceCategory.INCONCLUSIVE:
            status = "INCONCLUSIVE"
            conf = leading.confidence
            summary = f"Evidence inconclusive for '{leading.column or leading.candidate_id}'."
        else:
            status = "DIAGNOSED"
            conf = leading.confidence
            summary = (
                f"Leading candidate '{leading.candidate_id}' ({leading.fault_origin.value}, "
                f"heuristic score={leading.score}, confidence={leading.confidence.value})."
            )

        return DeterministicRCAReport(
            incident_id=incident_id,
            analysis_status=status,
            source_vs_transformation=overall_origin,
            leading_candidate=leading,
            ranked_candidates=tuple(candidates),
            observed_facts=all_facts,
            affected_models=tuple(affected_models),
            affected_columns=tuple(affected_columns),
            overall_confidence=conf,
            diagnostics_and_limitations=tuple(limitations),
            summary=summary,
        )

    @staticmethod
    def write_report(
        report: DeterministicRCAReport,
        *,
        json_path: Path,
        md_path: Path | None = None,
    ) -> tuple[Path, Path | None]:
        jp = Path(json_path)
        jp.parent.mkdir(parents=True, exist_ok=True)
        jp.write_text(json.dumps(report.to_dict(), indent=2, sort_keys=True) + "\n", encoding="utf-8")
        mp_out: Path | None = None
        if md_path is not None:
            mp = Path(md_path)
            mp.parent.mkdir(parents=True, exist_ok=True)
            mp.write_text(render_rca_markdown(report), encoding="utf-8")
            mp_out = mp.resolve()
        return jp.resolve(), mp_out

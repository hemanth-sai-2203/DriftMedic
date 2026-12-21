"""Deterministic evidence fusion, source-vs-transformation discrimination, and ranking.

IMPORTANT:
- Ranking scores are transparent, reproducible HEURISTIC scores — NOT calibrated
  probabilities.
- Runtime code NEVER inspects scenario IDs, fault labels, or ground-truth diagnoses.
- Absence of an upstream anomaly is NOT proof that upstream source data is healthy.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from enum import Enum
from typing import Any

from analytics.root_cause.evidence_normalizer import NormalizedEvidence


class FaultOrigin(str, Enum):
    SOURCE_LEVEL = "SOURCE_LEVEL"
    TRANSFORMATION_LEVEL = "TRANSFORMATION_LEVEL"
    BOTH_OR_CASCADE = "BOTH_OR_CASCADE"
    INCONCLUSIVE = "INCONCLUSIVE"


class ConfidenceCategory(str, Enum):
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"
    INCONCLUSIVE = "INCONCLUSIVE"


# Documented heuristic scoring weights (sum of positive components capped cleanly).
# Rationale:
# - Deterministic DQ rule failures carry stronger direct contract evidence (40 pts)
#   than statistical anomalies (25 pts), which can reflect legitimate volatility.
# - Verified SQL lineage / blast radius adds structural corroboration (20 pts).
# - Multiple independent evidence phases (DQ + Anomaly + Lineage) add corroboration (15 pts).
# - Contradicting evidence (e.g., passing rule on the exact same scope) subtracts 15 pts.
WEIGHT_DQ_FAILURE = 40
WEIGHT_STATISTICAL_ANOMALY = 25
WEIGHT_LINEAGE_CORROBORATION = 20
WEIGHT_CROSS_PHASE_BONUS = 15
PENALTY_CONTRADICTION = 15

_SOURCE_DQ_GROUPS = frozenset(
    {
        "GROUP_1_COLUMN_NULL_RATES",
        "GROUP_2_EXACT_AND_OVERLAP_DUPLICATES",
        "GROUP_4_INVALID_QUANTITY",
        "GROUP_5_INVALID_PRICE",
        "GROUP_6_INVALID_DATE_AND_ID_FORMATS",
        "GROUP_7_SCHEMA_AND_INVOICE_CONSISTENCY",
        "GROUP_8_VOLUME_AND_MISSING_BATCH",
    }
)


@dataclass(frozen=True)
class RootCauseCandidate:
    candidate_id: str
    title: str
    fault_origin: FaultOrigin
    relation: str | None
    column: str | None
    supporting_evidence_ids: tuple[str, ...]
    contradicting_evidence_ids: tuple[str, ...]
    lineage_summary: str
    score: int
    score_components: dict[str, int]
    confidence: ConfidenceCategory
    rationale: str
    limitations: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "candidate_id": self.candidate_id,
            "title": self.title,
            "fault_origin": self.fault_origin.value,
            "relation": self.relation,
            "column": self.column,
            "supporting_evidence_ids": list(self.supporting_evidence_ids),
            "contradicting_evidence_ids": list(self.contradicting_evidence_ids),
            "lineage_summary": self.lineage_summary,
            "score": self.score,
            "score_components": self.score_components,
            "confidence": self.confidence.value,
            "rationale": self.rationale,
            "limitations": list(self.limitations),
        }


def _confidence_from_evidence(
    *,
    score: int,
    has_dq_fail: bool,
    has_anomaly: bool,
    has_lineage: bool,
    contradiction_count: int,
    score_gap_to_runner_up: int,
) -> ConfidenceCategory:
    if score <= 0:
        return ConfidenceCategory.INCONCLUSIVE
    if (
        has_dq_fail
        and has_lineage
        and contradiction_count == 0
        and score >= 60
        and score_gap_to_runner_up >= 15
    ):
        return ConfidenceCategory.HIGH
    if (has_dq_fail or (has_anomaly and has_lineage)) and score >= 40:
        return ConfidenceCategory.MEDIUM
    if has_anomaly or has_dq_fail:
        return ConfidenceCategory.LOW
    return ConfidenceCategory.INCONCLUSIVE


def generate_and_rank_candidates(
    evidence: list[NormalizedEvidence],
) -> tuple[list[RootCauseCandidate], FaultOrigin, list[str]]:
    """Fuse normalized Phase 11/12/13 evidence into ranked deterministic candidates."""
    dq_fails = [e for e in evidence if e.phase == "phase11_dq" and e.status == "FAIL"]
    dq_passes = [e for e in evidence if e.phase == "phase11_dq" and e.status == "PASS"]
    anomalies = [e for e in evidence if e.phase == "phase12_anomaly" and e.status == "ANOMALY"]
    lineage_ev = [e for e in evidence if e.phase == "phase13_lineage" and e.status == "RESOLVED"]

    if not dq_fails and not anomalies:
        return (
            [],
            FaultOrigin.INCONCLUSIVE,
            ["No deterministic DQ failures or statistical anomalies present; zero incident candidates generated."],
        )

    # Group findings by column key (fallback to category when column is absent)
    buckets: dict[str, dict[str, list[NormalizedEvidence]]] = {}

    def _bucket(key: str) -> dict[str, list[NormalizedEvidence]]:
        return buckets.setdefault(
            key, {"dq_fail": [], "dq_pass": [], "anomaly": [], "lineage": []}
        )

    for e in dq_fails:
        _bucket(e.column or e.category)["dq_fail"].append(e)
    for e in dq_passes:
        if (e.column or e.category) in buckets:
            _bucket(e.column or e.category)["dq_pass"].append(e)
    for e in anomalies:
        _bucket(e.column or e.category)["anomaly"].append(e)
    for e in lineage_ev:
        if e.column and e.column in buckets:
            _bucket(e.column)["lineage"].append(e)

    raw_scored: list[dict[str, Any]] = []
    for key in sorted(buckets):
        b = buckets[key]
        if not b["dq_fail"] and not b["anomaly"]:
            continue

        has_dq = len(b["dq_fail"]) > 0
        has_anom = len(b["anomaly"]) > 0
        has_lin = len(b["lineage"]) > 0
        contradictions = b["dq_pass"]

        # Avoid double-counting multiple correlated rules/monitors in the same bucket:
        # each evidence phase contributes its bounded weight once.
        dq_pts = WEIGHT_DQ_FAILURE if has_dq else 0
        anom_pts = WEIGHT_STATISTICAL_ANOMALY if has_anom else 0
        lin_pts = WEIGHT_LINEAGE_CORROBORATION if has_lin else 0
        phase_count = int(has_dq) + int(has_anom) + int(has_lin)
        bonus_pts = WEIGHT_CROSS_PHASE_BONUS if phase_count >= 2 else 0
        penalty_pts = -PENALTY_CONTRADICTION if contradictions else 0

        total = max(0, dq_pts + anom_pts + lin_pts + bonus_pts + penalty_pts)

        # Source-vs-transformation classification
        in_source_group = any(e.category in _SOURCE_DQ_GROUPS for e in b["dq_fail"])
        downstream_only_anom = has_anom and not has_dq
        if in_source_group and has_anom:
            origin = FaultOrigin.BOTH_OR_CASCADE
        elif in_source_group and not downstream_only_anom:
            origin = FaultOrigin.SOURCE_LEVEL
        elif downstream_only_anom and any(
            (e.relation or "").startswith(("int_", "fct_", "marts.")) for e in b["anomaly"]
        ):
            origin = FaultOrigin.TRANSFORMATION_LEVEL
        else:
            origin = FaultOrigin.INCONCLUSIVE

        rep = (b["dq_fail"] or b["anomaly"])[0]
        supporting = tuple(sorted({e.evidence_id for e in (*b["dq_fail"], *b["anomaly"], *b["lineage"])}))
        contradicting = tuple(sorted({e.evidence_id for e in contradictions}))
        lin_summary = (
            b["lineage"][0].explanation
            if b["lineage"]
            else "No matching Phase 13 SQL lineage evidence attached for this candidate."
        )
        limitations: list[str] = []
        if not has_lin:
            limitations.append("Lineage blast-radius evidence unavailable for this candidate.")
        if downstream_only_anom:
            limitations.append(
                "Absence of an upstream DQ failure is NOT proof that source data is healthy."
            )
        if contradictions:
            limitations.append(
                f"{len(contradictions)} passing DQ rule(s) overlap this column scope."
            )

        raw_scored.append(
            {
                "key": key,
                "title": (
                    f"Potential {origin.value.lower().replace('_', ' ')} issue involving '{key}'"
                ),
                "origin": origin,
                "relation": rep.relation,
                "column": rep.column,
                "supporting": supporting,
                "contradicting": contradicting,
                "lin_summary": lin_summary,
                "score": total,
                "components": {
                    "dq_failure_weight": dq_pts,
                    "anomaly_weight": anom_pts,
                    "lineage_corroboration_weight": lin_pts,
                    "cross_phase_bonus": bonus_pts,
                    "contradiction_penalty": penalty_pts,
                },
                "has_dq": has_dq,
                "has_anom": has_anom,
                "has_lin": has_lin,
                "limitations": tuple(limitations),
            }
        )

    # Sort deterministically: highest score first, then key name
    raw_scored.sort(key=lambda item: (-item["score"], item["key"]))

    candidates: list[RootCauseCandidate] = []
    for idx, item in enumerate(raw_scored, start=1):
        gap = (item["score"] - raw_scored[idx]["score"]) if idx < len(raw_scored) else item["score"]
        conf = _confidence_from_evidence(
            score=item["score"],
            has_dq_fail=item["has_dq"],
            has_anomaly=item["has_anom"],
            has_lineage=item["has_lin"],
            contradiction_count=len(item["contradicting"]),
            score_gap_to_runner_up=gap,
        )
        candidates.append(
            RootCauseCandidate(
                candidate_id=f"rca_cand_{idx}_{item['key']}",
                title=item["title"],
                fault_origin=item["origin"],
                relation=item["relation"],
                column=item["column"],
                supporting_evidence_ids=item["supporting"],
                contradicting_evidence_ids=item["contradicting"],
                lineage_summary=item["lin_summary"],
                score=item["score"],
                score_components=item["components"],
                confidence=conf,
                rationale=(
                    f"Ranked #{idx} (heuristic score={item['score']}; "
                    f"dq={item['components']['dq_failure_weight']}, "
                    f"anomaly={item['components']['anomaly_weight']}, "
                    f"lineage={item['components']['lineage_corroboration_weight']}, "
                    f"bonus={item['components']['cross_phase_bonus']}, "
                    f"penalty={item['components']['contradiction_penalty']}). "
                    "Score is deterministic and NOT a calibrated probability."
                ),
                limitations=item["limitations"],
            )
        )

    # Overall source-vs-transformation classification
    origins = {c.fault_origin for c in candidates[:2] if c.score == candidates[0].score}
    if len(origins) == 1:
        overall_origin = next(iter(origins))
    elif origins:
        overall_origin = FaultOrigin.BOTH_OR_CASCADE
    else:
        overall_origin = FaultOrigin.INCONCLUSIVE

    notes: list[str] = []
    if len(candidates) > 1 and candidates[0].score == candidates[1].score:
        notes.append(
            "Top candidates are tied in heuristic score; attribution is ambiguous without additional evidence."
        )
    return candidates, overall_origin, notes

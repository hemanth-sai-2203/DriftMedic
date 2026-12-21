"""Reproducible offline evaluation harness for lineage, RCA, agentic, and remediation layers.

Ground-truth expectations live ONLY inside this evaluation layer — never inside runtime
detection, RCA, or agent modules.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any


@dataclass(frozen=True)
class EdgeEvaluationResult:
    correct_count: int
    missed_edges: list[tuple[str, str]]
    extra_edges: list[tuple[str, str]]
    precision: float
    recall: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def evaluate_lineage_edges(
    expected_edges: set[tuple[str, str]],
    actual_edges: set[tuple[str, str]],
) -> EdgeEvaluationResult:
    """Compare expected ground-truth lineage edges against SQLGlot-extracted edges."""
    correct = expected_edges & actual_edges
    missed = sorted(expected_edges - actual_edges)
    extra = sorted(actual_edges - expected_edges)
    precision = round(len(correct) / len(actual_edges), 4) if actual_edges else 0.0
    recall = round(len(correct) / len(expected_edges), 4) if expected_edges else 0.0
    return EdgeEvaluationResult(
        correct_count=len(correct),
        missed_edges=missed,
        extra_edges=extra,
        precision=precision,
        recall=recall,
    )


def evaluate_rca_cases(cases: list[dict[str, Any]]) -> dict[str, Any]:
    """Evaluate deterministic RCA outcomes against ground-truth expectations.

    Each case dict expects:
      - `expected_leading_candidate`: str | None
      - `expected_source_vs_transformation`: str
      - `actual_report`: dict (output of DeterministicRCAReport.to_dict())
    """
    total = len(cases)
    if total == 0:
        return {"total": 0, "leading_accuracy": 0.0, "svt_accuracy": 0.0, "inconclusive_count": 0}

    leading_hits = 0
    svt_hits = 0
    inconclusive = 0
    for c in cases:
        rep = c["actual_report"]
        leading = (rep.get("leading_candidate") or {}).get("candidate_id")
        if leading is None:
            inconclusive += 1
        if leading == c.get("expected_leading_candidate"):
            leading_hits += 1
        if rep.get("source_vs_transformation") == c.get("expected_source_vs_transformation"):
            svt_hits += 1

    return {
        "total": total,
        "leading_accuracy": round(leading_hits / total, 4),
        "svt_accuracy": round(svt_hits / total, 4),
        "inconclusive_count": inconclusive,
    }


def evaluate_agent_outcomes(results: list[dict[str, Any]]) -> dict[str, Any]:
    """Evaluate Phase 16 agentic investigation runs for grounding and safety."""
    total = len(results)
    if total == 0:
        return {
            "total": 0,
            "completed_or_inconclusive": 0,
            "invalid_citations_stripped": 0,
            "blocked_tool_calls": 0,
        }

    done = sum(1 for r in results if r.get("status") in ("COMPLETED", "INCONCLUSIVE"))
    invalid_cites = sum(len(r.get("invalid_citations", [])) for r in results)
    blocked_tools = sum(
        1
        for r in results
        for tc in r.get("tool_calls", [])
        if tc.get("status") == "BLOCKED"
    )
    return {
        "total": total,
        "completed_or_inconclusive": done,
        "invalid_citations_stripped": invalid_cites,
        "blocked_tool_calls": blocked_tools,
    }

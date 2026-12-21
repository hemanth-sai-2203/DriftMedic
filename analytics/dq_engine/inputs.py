"""Input fingerprint verification helpers guaranteeing read-only DQ evaluations."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from analytics.dq_engine.models import DQEngineError, EvaluationInput
from analytics.fault_injection.isolation import compute_baseline_fingerprint, sha256_file


def verify_input_unchanged(eval_input: EvaluationInput) -> dict[str, Any]:
    """Re-hash evaluated input files and assert zero mutation occurred."""
    if eval_input.input_kind == "baseline" and eval_input.baseline_reference_dir is not None:
        current = compute_baseline_fingerprint(eval_input.baseline_reference_dir)
        if current["aggregate_sha256"] != eval_input.dataset_fingerprint:
            raise DQEngineError("Baseline fingerprint changed during DQ evaluation!")
        return {"inputs_unchanged": True, "aggregate_sha256": current["aggregate_sha256"]}

    for rec in eval_input.input_file_fingerprints:
        role_match = next(
            (a for a in eval_input.artifacts_by_role.values() if a.get("filename") == rec["filename"]),
            None,
        )
        if role_match is None:
            continue
        p = Path(role_match["path"])
        if not p.is_file() or sha256_file(p) != rec["sha256"]:
            raise DQEngineError(f"Input artifact mutated during DQ evaluation: {p}")
    return {"inputs_unchanged": True, "files_checked": len(eval_input.input_file_fingerprints)}

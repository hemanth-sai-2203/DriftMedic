"""Read-only adapter for the immutable Phase 3 Online Retail II baseline."""

from __future__ import annotations

from pathlib import Path

from analytics.dq_engine.baseline import EXPECTED_SOURCE_HEADERS, ensure_baseline_dir
from analytics.dq_engine.models import EvaluationInput
from analytics.fault_injection.isolation import DEFAULT_BASELINE_DIR, compute_baseline_fingerprint


def load_baseline_input(baseline_dir: Path = DEFAULT_BASELINE_DIR) -> EvaluationInput:
    resolved = ensure_baseline_dir(baseline_dir)
    fp = compute_baseline_fingerprint(resolved)
    return EvaluationInput(
        input_kind="baseline",
        dataset_fingerprint=fp["aggregate_sha256"],
        source_path=str(resolved),
        run_id=None,
        provenance_scenario_id=None,
        artifacts_by_role={},
        raw_headers_expected=EXPECTED_SOURCE_HEADERS,
        input_file_fingerprints=list(fp["files"]),
        baseline_reference_dir=resolved,
        extra_context={"workbook_sha256": fp.get("workbook_sha256")},
    )

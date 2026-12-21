"""Read-only adapters for Phase 10 fault-run manifests and standalone artifacts.

CRITICAL ANTI-LEAKAGE GUARANTEE:
These adapters NEVER copy or expose expected_root_cause, expected_diagnosis,
expected_evidence, expected_metrics, expected_outcome, or ground_truth_label.
Only physical artifact paths, checksums, and provenance metadata are loaded.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from analytics.dq_engine.baseline import EXPECTED_SOURCE_HEADERS
from analytics.dq_engine.models import DQEngineError, EvaluationInput
from analytics.fault_injection.isolation import (
    DEFAULT_BASELINE_DIR,
    DEFAULT_FAULT_LAB_ROOT,
    sha256_file,
)
from analytics.fault_injection.manifests import ManifestManager


def _infer_artifact_role(path: Path) -> str:
    """Infer an artifact's structural role from its actual contents (never scenario ID)."""
    name = path.name.lower()
    if name.endswith(".json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            raise DQEngineError(f"Malformed JSON artifact '{path}': {exc}") from exc
        if isinstance(data, dict):
            if "declared_expected_rows" in data and "actual_rows" in data:
                return "precommit_integrity_report"
            if "available_batch_count" in data and "expected_batch_count" in data:
                return "simulated_batch_metadata"
            if "distinct_batch_ids_sharing_sha256" in data:
                return "batch_provenance_registry"
            if "missing_expected_headers" in data and "unexpected_headers" in data:
                return "schema_contract_diff"
            if "canonical_valid_sale_total" in data and "dropped_rows" in data:
                return "over_filtering_reconciliation"
            if "simulated_ingested_at_utc" in data and "expected_arrival_utc" in data:
                return "simulated_replay_freshness_metadata"
            if "mixed_null_customer_invoice_count" in data:
                return "control_verification_report"
            if "cancellation_return_count" in data and "inventory_adjustment_count" in data:
                return "control_verification_report"
            if "primary_original_repeated_pairs" in data:
                return "control_verification_report"
            if "closed_days_count" in data:
                return "control_verification_report"
            if "is_partial_boundary_day" in data:
                return "control_verification_report"
    return "generic_artifact"


def load_fault_run_input(
    run_id_or_path: str | Path,
    *,
    fault_lab_root: Path = DEFAULT_FAULT_LAB_ROOT,
    baseline_dir: Path = DEFAULT_BASELINE_DIR,
) -> EvaluationInput:
    """Load a Phase 10 manifest strictly for artifact paths and provenance (no ground truth)."""
    mgr = ManifestManager(fault_lab_root)
    manifest = mgr.load_manifest(run_id_or_path)

    artifacts_by_role: dict[str, dict[str, Any]] = {}
    file_fps: list[dict[str, Any]] = []
    for art in manifest.get("output_artifacts", []):
        role = art.get("artifact_role")
        path_str = art.get("path")
        if not role or not path_str:
            continue
        p = Path(path_str)
        if not p.is_file():
            raise DQEngineError(f"Output artifact referenced by run '{manifest['run_id']}' is missing: {p}")
        actual_sha = sha256_file(p)
        if art.get("sha256") and actual_sha != art["sha256"]:
            raise DQEngineError(
                f"Output artifact checksum mismatch for '{p}': "
                f"manifest={art['sha256']} actual={actual_sha}"
            )
        artifacts_by_role[role] = {
            "path": str(p.resolve()),
            "filename": p.name,
            "format": art.get("format"),
            "record_count": art.get("record_count"),
            "sha256": actual_sha,
        }
        file_fps.append({"filename": p.name, "sha256": actual_sha, "size_bytes": p.stat().st_size})

    # Deliberately pass ONLY structural/provenance fields — NEVER ground-truth expectations.
    return EvaluationInput(
        input_kind="fault_run",
        dataset_fingerprint=manifest["baseline_fingerprint"]["aggregate_sha256"],
        source_path=str(mgr.manifest_path_for(manifest["run_id"]).resolve())
        if mgr.manifest_path_for(manifest["run_id"]).is_file()
        else str(run_id_or_path),
        run_id=manifest["run_id"],
        provenance_scenario_id=manifest.get("scenario_id"),
        artifacts_by_role=artifacts_by_role,
        raw_headers_expected=EXPECTED_SOURCE_HEADERS,
        input_file_fingerprints=file_fps,
        baseline_reference_dir=baseline_dir.resolve() if baseline_dir.is_dir() else None,
        extra_context={
            "manifest_baseline_sha256": manifest["baseline_fingerprint"]["aggregate_sha256"],
            "manifest_execution_status": manifest.get("execution_status"),
        },
    )


def load_artifact_input(
    artifact_path: Path,
    *,
    baseline_dir: Path = DEFAULT_BASELINE_DIR,
) -> EvaluationInput:
    """Load a standalone JSON or JSONL.GZ artifact without any Phase 10 manifest."""
    resolved = Path(artifact_path).resolve()
    if not resolved.is_file():
        raise DQEngineError(f"Artifact file not found: {resolved}")
    role = _infer_artifact_role(resolved)
    sha = sha256_file(resolved)
    return EvaluationInput(
        input_kind="artifact",
        dataset_fingerprint=sha,
        source_path=str(resolved),
        run_id=None,
        provenance_scenario_id=None,
        artifacts_by_role={
            role: {
                "path": str(resolved),
                "filename": resolved.name,
                "format": "jsonl.gz" if resolved.name.endswith(".jsonl.gz") else "json",
                "record_count": None,
                "sha256": sha,
            }
        },
        raw_headers_expected=EXPECTED_SOURCE_HEADERS,
        input_file_fingerprints=[{"filename": resolved.name, "sha256": sha, "size_bytes": resolved.stat().st_size}],
        baseline_reference_dir=baseline_dir.resolve() if baseline_dir.is_dir() else None,
        extra_context={},
    )

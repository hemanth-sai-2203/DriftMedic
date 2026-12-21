"""Execution manifest creation, schema validation, and run comparison."""

from __future__ import annotations

import gzip
import io
import json
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from analytics.fault_injection.catalogue import canonical_sha256
from analytics.fault_injection.isolation import sha256_file
from analytics.fault_injection.models import ExecutionStatus, FaultInjectionError

REQUIRED_MANIFEST_FIELDS = (
    "run_id",
    "scenario_id",
    "scenario_type",
    "scenario_name",
    "started_at_utc",
    "completed_at_utc",
    "execution_status",
    "execution_backend",
    "baseline_fingerprint",
    "scenario_definition_fingerprint",
    "selection_strategy",
    "selected_record_count",
    "selected_record_identifiers",
    "injection_parameters",
    "injection_operations",
    "output_artifacts",
    "pre_injection_metrics",
    "post_injection_metrics",
    "expected_outcome",
    "validation_results",
    "reproducibility_metadata",
    "isolation_verification",
    "error_details",
)

INLINE_IDENTIFIER_LIMIT = 100


class _ExactJsonEncoder(json.JSONEncoder):
    """Deterministic JSON encoder converting Decimal cleanly to string without float loss."""

    def default(self, obj: Any) -> Any:
        if isinstance(obj, Decimal):
            return str(obj)
        if isinstance(obj, Path):
            return str(obj)
        return super().default(obj)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def write_deterministic_json(path: Path, payload: Any) -> str:
    text = json.dumps(
        payload,
        cls=_ExactJsonEncoder,
        indent=2,
        sort_keys=True,
        ensure_ascii=False,
    )
    path.write_text(text + "\n", encoding="utf-8")
    return sha256_file(path)


def store_selected_identifiers(
    *,
    identifiers: list[dict[str, Any]],
    artifacts_dir: Path,
    run_id: str,
) -> tuple[Any, str]:
    """Return manifest field value and deterministic SHA-256 over selected identifiers."""
    digest = canonical_sha256(identifiers)
    if len(identifiers) <= INLINE_IDENTIFIER_LIMIT:
        return identifiers, digest

    out_path = artifacts_dir / f"{run_id}_selected_identifiers.jsonl.gz"
    with gzip.GzipFile(filename=out_path, mode="wb", mtime=0) as gz_out:
        with io.TextIOWrapper(gz_out, encoding="utf-8", newline="\n") as fh:
            for row in identifiers:
                fh.write(json.dumps(row, sort_keys=True, ensure_ascii=False) + "\n")

    return {
        "stored_separately": True,
        "artifact_path": str(out_path.resolve()),
        "artifact_filename": out_path.name,
        "file_sha256": sha256_file(out_path),
        "identifiers_canonical_sha256": digest,
        "count": len(identifiers),
    }, digest


class ManifestManager:
    """Creates, validates, loads, and compares execution manifests."""

    def __init__(self, fault_lab_root: Path) -> None:
        self.fault_lab_root = Path(fault_lab_root)
        self.manifests_dir = self.fault_lab_root / "manifests"

    def manifest_path_for(self, run_id: str) -> Path:
        return self.manifests_dir / f"{run_id}.manifest.json"

    def write_manifest(self, manifest: dict[str, Any], *, target_path: Path | None = None) -> Path:
        self.validate_manifest_schema(manifest)
        dest = target_path or self.manifest_path_for(manifest["run_id"])
        dest.parent.mkdir(parents=True, exist_ok=True)
        write_deterministic_json(dest, manifest)
        return dest.resolve()

    def load_manifest(self, run_id_or_path: str | Path) -> dict[str, Any]:
        candidate = Path(run_id_or_path)
        if not candidate.is_file():
            candidate = self.manifest_path_for(str(run_id_or_path))
        if not candidate.is_file():
            raise FaultInjectionError(f"Execution manifest not found for '{run_id_or_path}'.")
        try:
            data = json.loads(candidate.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            raise FaultInjectionError(f"Failed reading manifest {candidate}: {exc}") from exc
        self.validate_manifest_schema(data)
        return data

    @staticmethod
    def validate_manifest_schema(manifest: dict[str, Any]) -> None:
        if not isinstance(manifest, dict):
            raise FaultInjectionError("Manifest must be a JSON object.")
        missing = [f for f in REQUIRED_MANIFEST_FIELDS if f not in manifest]
        if missing:
            raise FaultInjectionError(f"Manifest missing required fields: {missing}")
        status = manifest.get("execution_status")
        valid_statuses = {s.value for s in ExecutionStatus}
        if status not in valid_statuses:
            raise FaultInjectionError(f"Invalid manifest execution_status '{status}'.")
        for ts_field in ("started_at_utc", "completed_at_utc"):
            ts_val = manifest.get(ts_field, "")
            if not isinstance(ts_val, str) or ("+00:00" not in ts_val and not ts_val.endswith("Z")):
                raise FaultInjectionError(f"Manifest field '{ts_field}' must be timezone-aware UTC ISO-8601.")

    @staticmethod
    def compare_manifests(m1: dict[str, Any], m2: dict[str, Any]) -> dict[str, Any]:
        """Compare two execution manifests, separating data equivalence from run metadata."""
        m1_outputs = [
            {
                "artifact_role": art.get("artifact_role"),
                "filename": art.get("filename"),
                "sha256": art.get("sha256"),
                "record_count": art.get("record_count"),
            }
            for art in m1.get("output_artifacts", [])
        ]
        m2_outputs = [
            {
                "artifact_role": art.get("artifact_role"),
                "filename": art.get("filename"),
                "sha256": art.get("sha256"),
                "record_count": art.get("record_count"),
            }
            for art in m2.get("output_artifacts", [])
        ]

        checks = {
            "same_scenario_id": m1["scenario_id"] == m2["scenario_id"],
            "same_baseline_fingerprint": (
                m1["baseline_fingerprint"]["aggregate_sha256"]
                == m2["baseline_fingerprint"]["aggregate_sha256"]
            ),
            "same_scenario_definition_fingerprint": (
                m1["scenario_definition_fingerprint"] == m2["scenario_definition_fingerprint"]
            ),
            "same_selected_record_count": m1["selected_record_count"] == m2["selected_record_count"],
            "same_selected_identifiers_fingerprint": (
                m1["reproducibility_metadata"].get("selected_identifiers_sha256")
                == m2["reproducibility_metadata"].get("selected_identifiers_sha256")
            ),
            "same_output_artifact_fingerprints": m1_outputs == m2_outputs,
            "same_post_injection_metrics": m1["post_injection_metrics"] == m2["post_injection_metrics"],
            "same_validation_results": m1["validation_results"] == m2["validation_results"],
        }

        metadata_differences = {
            "run_id": (m1["run_id"], m2["run_id"]),
            "started_at_utc": (m1["started_at_utc"], m2["started_at_utc"]),
            "completed_at_utc": (m1["completed_at_utc"], m2["completed_at_utc"]),
        }

        return {
            "run_id_1": m1["run_id"],
            "run_id_2": m2["run_id"],
            "data_equivalent": all(checks.values()),
            "checks": checks,
            "expected_run_metadata_differences": metadata_differences,
        }

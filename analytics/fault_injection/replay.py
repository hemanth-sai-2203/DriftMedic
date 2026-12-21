"""Deterministic ReplayManager and run validation/comparison utilities."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from analytics.fault_injection.isolation import (
    DEFAULT_BASELINE_DIR,
    DEFAULT_FAULT_LAB_ROOT,
    compute_baseline_fingerprint,
    sha256_file,
)
from analytics.fault_injection.manifests import ManifestManager
from analytics.fault_injection.models import ExecutionStatus, FaultInjectionError, ScenarioExecutionResult
from analytics.fault_injection.runner import ScenarioRunner
from analytics.validate_fault_scenarios import DEFAULT_CATALOGUE_PATH


class ReplayManager:
    """Reproduces previous runs strictly from the immutable baseline and compares runs."""

    def __init__(
        self,
        *,
        catalogue_path: Path = DEFAULT_CATALOGUE_PATH,
        baseline_dir: Path = DEFAULT_BASELINE_DIR,
        fault_lab_root: Path = DEFAULT_FAULT_LAB_ROOT,
    ) -> None:
        self.runner = ScenarioRunner(
            catalogue_path=catalogue_path,
            baseline_dir=baseline_dir,
            fault_lab_root=fault_lab_root,
        )
        self.manifests = ManifestManager(fault_lab_root)
        self.baseline_dir = Path(baseline_dir)

    def replay_run(
        self,
        source_run_id_or_path: str | Path,
        *,
        new_run_id: str | None = None,
        retain_artifacts: bool = True,
        allow_changed_baseline: bool = False,
    ) -> ScenarioExecutionResult:
        """Replay a prior run from the immutable baseline into a fresh workspace."""
        prev_manifest = self.manifests.load_manifest(source_run_id_or_path)
        scenario_id = prev_manifest["scenario_id"]

        if prev_manifest["execution_status"] != ExecutionStatus.SUCCEEDED.value:
            raise FaultInjectionError(
                f"Cannot replay run '{prev_manifest['run_id']}' with status '{prev_manifest['execution_status']}'."
            )

        current_baseline_fp = compute_baseline_fingerprint(self.baseline_dir)
        prev_baseline_sha = prev_manifest["baseline_fingerprint"].get("aggregate_sha256")
        if not allow_changed_baseline and current_baseline_fp["aggregate_sha256"] != prev_baseline_sha:
            raise FaultInjectionError(
                f"Baseline changed since run '{prev_manifest['run_id']}': "
                f"expected '{prev_baseline_sha}', found '{current_baseline_fp['aggregate_sha256']}'. "
                "Pass --allow-changed-baseline to run explicitly against the new baseline."
            )

        current_def_fp = self.runner.catalogue.scenario_definition_fingerprint(scenario_id)
        prev_def_fp = prev_manifest.get("scenario_definition_fingerprint")
        if not allow_changed_baseline and current_def_fp != prev_def_fp:
            raise FaultInjectionError(
                f"Scenario definition '{scenario_id}' changed since run '{prev_manifest['run_id']}'."
            )

        return self.runner.run_scenario(
            scenario_id,
            run_id=new_run_id,
            retain_artifacts=retain_artifacts,
            execution_backend=prev_manifest.get("execution_backend", "offline_fixture"),
        )

    def compare_runs(self, run_id_1: str | Path, run_id_2: str | Path) -> dict[str, Any]:
        m1 = self.manifests.load_manifest(run_id_1)
        m2 = self.manifests.load_manifest(run_id_2)
        return self.manifests.compare_manifests(m1, m2)

    def validate_run(self, run_id_or_path: str | Path) -> dict[str, Any]:
        """Validate manifest schema, baseline integrity, and retained artifact checksums."""
        manifest = self.manifests.load_manifest(run_id_or_path)
        current_fp = compute_baseline_fingerprint(self.baseline_dir)
        baseline_matches = (
            current_fp["aggregate_sha256"] == manifest["baseline_fingerprint"].get("aggregate_sha256")
        )

        artifact_checks: list[dict[str, Any]] = []
        all_retained_artifacts_valid = True
        for art in manifest.get("output_artifacts", []):
            p = Path(art["path"])
            if p.is_file():
                actual_sha = sha256_file(p)
                matches = actual_sha == art["sha256"]
                if not matches:
                    all_retained_artifacts_valid = False
                artifact_checks.append(
                    {"filename": art["filename"], "present": True, "checksum_valid": matches}
                )
            else:
                artifact_checks.append(
                    {"filename": art["filename"], "present": False, "checksum_valid": None}
                )

        # Also validate external selected_identifiers artifact if stored separately
        sel_ids = manifest.get("selected_record_identifiers")
        if isinstance(sel_ids, dict) and sel_ids.get("stored_separately"):
            sel_path = Path(sel_ids["artifact_path"])
            if sel_path.is_file():
                sel_ok = sha256_file(sel_path) == sel_ids["file_sha256"]
                if not sel_ok:
                    all_retained_artifacts_valid = False
                artifact_checks.append(
                    {"filename": sel_ids["artifact_filename"], "present": True, "checksum_valid": sel_ok}
                )

        valid = (
            manifest["execution_status"] == ExecutionStatus.SUCCEEDED.value
            and bool(manifest["validation_results"].get("oracle_passed"))
            and baseline_matches
            and all_retained_artifacts_valid
        )
        return {
            "run_id": manifest["run_id"],
            "scenario_id": manifest["scenario_id"],
            "execution_status": manifest["execution_status"],
            "baseline_matches_current": baseline_matches,
            "all_retained_artifacts_valid": all_retained_artifacts_valid,
            "artifact_checks": artifact_checks,
            "valid": valid,
        }

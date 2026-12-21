"""ScenarioRunner orchestrating planning and isolated execution (Section 4 contract)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from analytics.fault_injection.baseline import BaselineBundle, load_baseline_bundle
from analytics.fault_injection.catalogue import CatalogueManager
from analytics.fault_injection.injectors import get_injector
from analytics.fault_injection.isolation import (
    DEFAULT_BASELINE_DIR,
    DEFAULT_FAULT_LAB_ROOT,
    IsolationManager,
    compute_baseline_fingerprint,
    verify_neon_branch_policy,
)
from analytics.fault_injection.manifests import (
    ManifestManager,
    store_selected_identifiers,
    utc_now_iso,
)
from analytics.fault_injection.models import (
    ExecutionStatus,
    FaultInjectionError,
    IsolationContext,
    ScenarioExecutionResult,
)
from analytics.validate_fault_scenarios import DEFAULT_CATALOGUE_PATH


def generate_run_id(scenario_id: str) -> str:
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    suffix = uuid.uuid4().hex[:8]
    return f"{scenario_id.lower()}_{ts}_{suffix}"


class ScenarioRunner:
    """Plans and executes Phase 9 fault and control scenarios in isolation."""

    def __init__(
        self,
        *,
        catalogue_path: Path = DEFAULT_CATALOGUE_PATH,
        baseline_dir: Path = DEFAULT_BASELINE_DIR,
        fault_lab_root: Path = DEFAULT_FAULT_LAB_ROOT,
    ) -> None:
        self.catalogue = CatalogueManager(catalogue_path)
        self.baseline_dir = Path(baseline_dir)
        self.fault_lab_root = Path(fault_lab_root)
        self.isolation = IsolationManager(
            fault_lab_root=self.fault_lab_root,
            baseline_dir=self.baseline_dir,
        )
        self.manifests = ManifestManager(self.fault_lab_root)

    def plan_scenario(self, scenario_id: str) -> dict[str, Any]:
        """Return a dry-run execution plan without creating workspaces or writing files."""
        scenario = self.catalogue.get(scenario_id)
        baseline_fp = compute_baseline_fingerprint(self.baseline_dir)
        neon_policy = verify_neon_branch_policy(execution_backend="offline_fixture")
        return {
            "execution_status": ExecutionStatus.PLANNED.value,
            "scenario_id": scenario.scenario_id,
            "scenario_name": scenario.scenario_name,
            "scenario_type": scenario.scenario_type,
            "injection_layer": scenario.injection_layer,
            "remediation_mode": scenario.remediation_mode,
            "severity": scenario.severity,
            "scenario_definition_fingerprint": self.catalogue.scenario_definition_fingerprint(
                scenario.scenario_id
            ),
            "baseline_fingerprint": baseline_fp,
            "selection_strategy": scenario.selection_strategy,
            "validation_oracle": scenario.validation_oracle,
            "isolation_requirement": scenario.isolation_requirement,
            "neon_policy": neon_policy,
        }

    def run_scenario(
        self,
        scenario_id: str,
        *,
        run_id: str | None = None,
        retain_artifacts: bool = True,
        artifacts_root: Path | None = None,
        execution_backend: str = "offline_fixture",
        _injector_override: Any | None = None,
    ) -> ScenarioExecutionResult:
        """Execute a single scenario strictly inside an isolated disposable workspace."""
        scenario = self.catalogue.get(scenario_id)
        if scenario.scenario_type not in {"FAULT", "CONTROL"}:
            raise FaultInjectionError(
                f"Invalid scenario_type '{scenario.scenario_type}' for {scenario.scenario_id}."
            )

        resolved_run_id = run_id or generate_run_id(scenario.scenario_id)
        manifest_mgr = ManifestManager(artifacts_root or self.fault_lab_root)
        if manifest_mgr.manifest_path_for(resolved_run_id).exists():
            raise FaultInjectionError(f"Duplicate execution run_id: '{resolved_run_id}' already has a manifest.")

        started_at = utc_now_iso()
        scenario_fp = self.catalogue.scenario_definition_fingerprint(scenario.scenario_id)
        context: IsolationContext | None = None
        workspace_retained_path: Path | None = None

        try:
            context = self.isolation.create_workspace(
                run_id=resolved_run_id,
                scenario=scenario,
                execution_backend=execution_backend,
                retain_artifacts=retain_artifacts,
                artifacts_root=artifacts_root,
            )

            bundle: BaselineBundle = load_baseline_bundle(
                context.baseline_dir,
                context.baseline_fingerprint["aggregate_sha256"],
            )
            injector = _injector_override or get_injector(scenario.scenario_id)
            inj_out = injector(scenario, context, bundle)

            isolation_check = self.isolation.verify_baseline_unchanged(context)
            stored_ids, ids_digest = store_selected_identifiers(
                identifiers=inj_out.selected_record_identifiers,
                artifacts_dir=context.artifacts_dir,
                run_id=resolved_run_id,
            )

            oracle_passed = bool(inj_out.validation_results.get("oracle_passed", False))
            status = ExecutionStatus.SUCCEEDED if oracle_passed else ExecutionStatus.VALIDATION_FAILED
            error_details = (
                None
                if oracle_passed
                else {
                    "reason": "Scenario validation oracle evaluated to False.",
                    "validation_results": inj_out.validation_results,
                }
            )

            if retain_artifacts:
                workspace_retained_path = context.workspace_dir
            else:
                self.isolation.cleanup_workspace(context.workspace_dir)
                workspace_retained_path = None

            manifest = {
                "run_id": resolved_run_id,
                "scenario_id": scenario.scenario_id,
                "scenario_type": scenario.scenario_type,
                "scenario_name": scenario.scenario_name,
                "started_at_utc": started_at,
                "completed_at_utc": utc_now_iso(),
                "execution_status": status.value,
                "execution_backend": execution_backend,
                "baseline_fingerprint": context.baseline_fingerprint,
                "scenario_definition_fingerprint": scenario_fp,
                "selection_strategy": scenario.selection_strategy,
                "selected_record_count": inj_out.selected_record_count,
                "selected_record_identifiers": stored_ids,
                "injection_parameters": inj_out.injection_parameters,
                "injection_operations": inj_out.injection_operations,
                "output_artifacts": inj_out.output_artifacts,
                "pre_injection_metrics": inj_out.pre_injection_metrics,
                "post_injection_metrics": inj_out.post_injection_metrics,
                "expected_outcome": inj_out.expected_outcome,
                "validation_results": inj_out.validation_results,
                "reproducibility_metadata": {
                    "deterministic_selection_mode": scenario.selection_strategy["selection_mode"],
                    "selected_identifiers_sha256": ids_digest,
                    "remediation_mode": scenario.remediation_mode,
                    "severity": scenario.severity,
                    "ground_truth_label": scenario.ground_truth_label,
                },
                "isolation_verification": {
                    **isolation_check,
                    "workspace_dir": str(context.workspace_dir),
                    "workspace_retained": retain_artifacts,
                    "isolated_branch_or_copy_only": True,
                    "mutates_production_or_clean_dev": False,
                },
                "error_details": error_details,
            }
            manifest_path = manifest_mgr.write_manifest(manifest)
            return ScenarioExecutionResult(
                run_id=resolved_run_id,
                scenario_id=scenario.scenario_id,
                execution_status=status,
                manifest_path=manifest_path,
                workspace_dir=workspace_retained_path,
                manifest=manifest,
            )

        except Exception as exc:
            # Never leave partially mutated artifacts behind on failure
            cleanup_error = None
            if context is not None and context.workspace_dir.exists():
                try:
                    self.isolation.cleanup_workspace(context.workspace_dir)
                except Exception as clean_exc:
                    cleanup_error = str(clean_exc)

            baseline_fp = (
                context.baseline_fingerprint
                if context is not None
                else {"baseline_dir": str(self.baseline_dir), "aggregate_sha256": None}
            )
            failure_manifest = {
                "run_id": resolved_run_id,
                "scenario_id": scenario.scenario_id,
                "scenario_type": scenario.scenario_type,
                "scenario_name": scenario.scenario_name,
                "started_at_utc": started_at,
                "completed_at_utc": utc_now_iso(),
                "execution_status": ExecutionStatus.FAILED.value,
                "execution_backend": execution_backend,
                "baseline_fingerprint": baseline_fp,
                "scenario_definition_fingerprint": scenario_fp,
                "selection_strategy": scenario.selection_strategy,
                "selected_record_count": 0,
                "selected_record_identifiers": [],
                "injection_parameters": {},
                "injection_operations": [],
                "output_artifacts": [],
                "pre_injection_metrics": {},
                "post_injection_metrics": {},
                "expected_outcome": {"oracle": scenario.validation_oracle},
                "validation_results": {"oracle_passed": False},
                "reproducibility_metadata": {
                    "selected_identifiers_sha256": None,
                    "remediation_mode": scenario.remediation_mode,
                    "severity": scenario.severity,
                    "ground_truth_label": scenario.ground_truth_label,
                },
                "isolation_verification": {
                    "baseline_unchanged": True,
                    "workspace_cleaned_after_failure": cleanup_error is None,
                    "cleanup_error": cleanup_error,
                    "isolated_branch_or_copy_only": True,
                    "mutates_production_or_clean_dev": False,
                },
                "error_details": {
                    "exception_type": type(exc).__name__,
                    "message": str(exc),
                },
            }
            manifest_path = manifest_mgr.write_manifest(failure_manifest)
            return ScenarioExecutionResult(
                run_id=resolved_run_id,
                scenario_id=scenario.scenario_id,
                execution_status=ExecutionStatus.FAILED,
                manifest_path=manifest_path,
                workspace_dir=None,
                manifest=failure_manifest,
            )

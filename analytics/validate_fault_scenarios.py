"""Offline validator for DriftMedic Phase 9 fault and control scenario catalogue.

Validates structural integrity, scenario counts, required ground-truth fields,
deterministic selection metadata, nine-group DQ metric coverage, remediation modes,
severity values, and branch/copy isolation invariants without any database or
network connection.
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CATALOGUE_PATH = REPO_ROOT / "analytics" / "config" / "fault_scenarios.yaml"

EXPECTED_FAULT_IDS = tuple(f"F{i:02d}" for i in range(1, 15))
EXPECTED_CONTROL_IDS = tuple(f"C{i:02d}" for i in range(1, 6))
EXPECTED_SCENARIO_IDS = EXPECTED_FAULT_IDS + EXPECTED_CONTROL_IDS

ALLOWED_SCENARIO_TYPES = frozenset({"FAULT", "CONTROL"})
ALLOWED_INJECTION_LAYERS = frozenset(
    {"source", "ingestion", "raw", "staging", "intermediate", "mart", "replay"}
)
ALLOWED_REMEDIATION_MODES = frozenset(
    {"PATCH_CANDIDATE", "ESCALATE_UPSTREAM", "RETRY_OR_REPLAY", "NO_ACTION_EXPECTED"}
)
ALLOWED_SEVERITIES = frozenset({"CRITICAL", "HIGH", "MEDIUM", "LOW"})
ALLOWED_SELECTION_MODES = frozenset(
    {"FULL_SLICE", "DETERMINISTIC_SUBSET", "SCHEMA_LEVEL", "BASELINE_FULL_POPULATION"}
)

EXPECTED_DQ_GROUP_IDS = {
    1: "GROUP_1_COLUMN_NULL_RATES",
    2: "GROUP_2_EXACT_AND_OVERLAP_DUPLICATES",
    3: "GROUP_3_REPEATED_INVOICE_STOCKCODE",
    4: "GROUP_4_INVALID_QUANTITY",
    5: "GROUP_5_INVALID_PRICE",
    6: "GROUP_6_INVALID_DATE_AND_ID_FORMATS",
    7: "GROUP_7_SCHEMA_AND_INVOICE_CONSISTENCY",
    8: "GROUP_8_VOLUME_AND_MISSING_BATCH",
    9: "GROUP_9_SIMULATED_FRESHNESS",
}

REQUIRED_TOP_LEVEL_KEYS = (
    "version",
    "phase",
    "target_dataset",
    "approved_workbook_sha256",
    "reference_trading_day",
    "dq_metric_groups",
    "simulated_replay_metadata_contract",
    "scenarios",
)

REQUIRED_SCENARIO_FIELDS = (
    "scenario_id",
    "scenario_name",
    "scenario_type",
    "fault_family",
    "injection_layer",
    "target_component",
    "injection_mechanism",
    "selection_strategy",
    "ground_truth_label",
    "expected_root_cause",
    "expected_evidence",
    "expected_metrics",
    "unaffected_metrics",
    "expected_business_impact",
    "expected_diagnosis",
    "expected_safe_remediation",
    "remediation_mode",
    "severity",
    "reproducibility",
    "validation_oracle",
    "isolation_requirement",
)

REQUIRED_SELECTION_FIELDS = (
    "selection_mode",
    "source_relation",
    "filter_conditions",
    "ordering_key",
    "expected_selected_count",
    "tie_breaker",
    "eligibility_and_safety_constraints",
)

REQUIRED_ISOLATION_FIELDS = (
    "isolated_branch_or_copy_only",
    "mutates_production_or_clean_dev",
    "execution_target",
)


@dataclass(frozen=True)
class ValidationSummary:
    """Summary returned when catalogue validation succeeds."""

    total_scenarios: int
    fault_count: int
    control_count: int
    covered_dq_groups: tuple[str, ...]


class CatalogueValidationError(ValueError):
    """Raised when the scenario catalogue fails one or more validation rules."""

    def __init__(self, errors: list[str]) -> None:
        self.errors = errors
        message = "Fault scenario catalogue validation failed:\n" + "\n".join(
            f"  - {err}" for err in errors
        )
        super().__init__(message)


def _is_non_empty_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _is_non_empty_list_of_text(value: Any) -> bool:
    return (
        isinstance(value, list)
        and len(value) > 0
        and all(_is_non_empty_text(item) for item in value)
    )


def _validate_top_level(data: Any, errors: list[str]) -> bool:
    if not isinstance(data, dict):
        errors.append("Top-level YAML document must be a mapping.")
        return False

    for key in REQUIRED_TOP_LEVEL_KEYS:
        if key not in data or data[key] in (None, "", []):
            errors.append(f"Top-level key '{key}' is missing or empty.")

    sha = data.get("approved_workbook_sha256")
    if not _is_non_empty_text(sha) or len(sha.strip()) != 64:
        errors.append("Top-level 'approved_workbook_sha256' must be a 64-character hex string.")

    replay_contract = data.get("simulated_replay_metadata_contract")
    if not isinstance(replay_contract, dict) or not replay_contract.get("required_fields"):
        errors.append("Top-level 'simulated_replay_metadata_contract.required_fields' must be non-empty.")

    return True


def _validate_dq_groups(data: dict[str, Any], errors: list[str]) -> set[str]:
    groups = data.get("dq_metric_groups")
    if not isinstance(groups, list):
        errors.append("Top-level 'dq_metric_groups' must be a list.")
        return set()

    declared_by_num: dict[int, str] = {}
    declared_ids: set[str] = set()
    for idx, entry in enumerate(groups):
        if not isinstance(entry, dict):
            errors.append(f"dq_metric_groups[{idx}] must be a mapping.")
            continue
        num = entry.get("group_number")
        gid = entry.get("group_id")
        status = entry.get("measurement_status")
        if not isinstance(num, int) or not _is_non_empty_text(gid):
            errors.append(f"dq_metric_groups[{idx}] missing valid 'group_number' or 'group_id'.")
            continue
        if gid in declared_ids:
            errors.append(f"Duplicate DQ group_id '{gid}' in 'dq_metric_groups'.")
        declared_ids.add(gid)
        declared_by_num[num] = gid
        if num == 9 and status != "DEFERRED":
            errors.append("Group 9 ('GROUP_9_SIMULATED_FRESHNESS') must have measurement_status = 'DEFERRED'.")
        elif num in range(1, 9) and status != "MEASURED":
            errors.append(f"Group {num} ('{gid}') must have measurement_status = 'MEASURED'.")

    for expected_num, expected_gid in EXPECTED_DQ_GROUP_IDS.items():
        if declared_by_num.get(expected_num) != expected_gid:
            errors.append(
                f"dq_metric_groups missing or mismatched Group {expected_num}: expected '{expected_gid}'."
            )
    return set(EXPECTED_DQ_GROUP_IDS.values()) & declared_ids


def _validate_selection_strategy(sid: str, selection: Any, errors: list[str]) -> None:
    if not isinstance(selection, dict):
        errors.append(f"[{sid}] field 'selection_strategy' must be a mapping.")
        return

    for field in REQUIRED_SELECTION_FIELDS:
        if field not in selection or selection[field] in (None, ""):
            errors.append(f"[{sid}] selection_strategy missing or empty field '{field}'.")

    mode = selection.get("selection_mode")
    if mode not in ALLOWED_SELECTION_MODES:
        errors.append(
            f"[{sid}] selection_strategy.selection_mode '{mode}' invalid; "
            f"expected one of {sorted(ALLOWED_SELECTION_MODES)}."
        )

    if mode == "DETERMINISTIC_SUBSET":
        count_val = selection.get("expected_selected_count")
        if not isinstance(count_val, int) or count_val <= 0:
            errors.append(
                f"[{sid}] selection_strategy.expected_selected_count must be a positive integer "
                "for selection_mode = 'DETERMINISTIC_SUBSET'."
            )
        for key_name in ("ordering_key", "tie_breaker"):
            key_val = selection.get(key_name, "")
            if not _is_non_empty_text(key_val) or key_val.strip().upper().startswith("N/A"):
                errors.append(
                    f"[{sid}] selection_strategy.{key_name} must specify deterministic ordering "
                    "for selection_mode = 'DETERMINISTIC_SUBSET'."
                )


def _validate_isolation_requirement(sid: str, isolation: Any, errors: list[str]) -> None:
    if not isinstance(isolation, dict):
        errors.append(f"[{sid}] field 'isolation_requirement' must be a mapping.")
        return

    for field in REQUIRED_ISOLATION_FIELDS:
        if field not in isolation:
            errors.append(f"[{sid}] isolation_requirement missing field '{field}'.")

    if isolation.get("isolated_branch_or_copy_only") is not True:
        errors.append(
            f"[{sid}] isolation_requirement.isolated_branch_or_copy_only must be boolean true."
        )
    if isolation.get("mutates_production_or_clean_dev") is not False:
        errors.append(
            f"[{sid}] isolation_requirement.mutates_production_or_clean_dev must be boolean false."
        )
    if not _is_non_empty_text(isolation.get("execution_target")):
        errors.append(f"[{sid}] isolation_requirement.execution_target must be non-empty.")


def validate_catalogue_data(data: Any) -> ValidationSummary:
    """Validate an already-parsed fault scenario catalogue dictionary."""
    errors: list[str] = []
    if not _validate_top_level(data, errors):
        raise CatalogueValidationError(errors)

    valid_dq_groups = _validate_dq_groups(data, errors)

    scenarios = data.get("scenarios")
    if not isinstance(scenarios, list):
        errors.append("Top-level 'scenarios' must be a list.")
        raise CatalogueValidationError(errors)

    if len(scenarios) != 19:
        errors.append(f"Expected exactly 19 scenarios, found {len(scenarios)}.")

    seen_ids: set[str] = set()
    duplicate_ids: set[str] = set()
    fault_count = 0
    control_count = 0
    covered_groups: set[str] = set()
    f14_covers_g9 = False

    for idx, scenario in enumerate(scenarios):
        if not isinstance(scenario, dict):
            errors.append(f"scenarios[{idx}] must be a mapping.")
            continue

        raw_id = scenario.get("scenario_id")
        sid = raw_id if _is_non_empty_text(raw_id) else f"scenarios[{idx}]"

        if _is_non_empty_text(raw_id):
            if raw_id in seen_ids:
                duplicate_ids.add(raw_id)
                errors.append(f"Duplicate scenario_id '{raw_id}'.")
            seen_ids.add(raw_id)

        for field in REQUIRED_SCENARIO_FIELDS:
            val = scenario.get(field)
            if val is None or val == "" or val == []:
                errors.append(f"[{sid}] missing or empty required field '{field}'.")

        if "confidence_criteria" in scenario and not _is_non_empty_text(
            scenario.get("confidence_criteria")
        ):
            errors.append(f"[{sid}] 'confidence_criteria' must not be empty when present.")

        stype = scenario.get("scenario_type")
        if stype not in ALLOWED_SCENARIO_TYPES:
            errors.append(
                f"[{sid}] invalid scenario_type '{stype}'; expected one of {sorted(ALLOWED_SCENARIO_TYPES)}."
            )
        elif stype == "FAULT":
            fault_count += 1
        elif stype == "CONTROL":
            control_count += 1

        layer = scenario.get("injection_layer")
        if layer not in ALLOWED_INJECTION_LAYERS:
            errors.append(
                f"[{sid}] invalid injection_layer '{layer}'; expected one of {sorted(ALLOWED_INJECTION_LAYERS)}."
            )

        severity = scenario.get("severity")
        if severity not in ALLOWED_SEVERITIES:
            errors.append(
                f"[{sid}] invalid severity '{severity}'; expected one of {sorted(ALLOWED_SEVERITIES)}."
            )

        rmode = scenario.get("remediation_mode")
        if rmode not in ALLOWED_REMEDIATION_MODES:
            errors.append(
                f"[{sid}] invalid remediation_mode '{rmode}'; expected one of {sorted(ALLOWED_REMEDIATION_MODES)}."
            )
        elif stype == "CONTROL" and rmode != "NO_ACTION_EXPECTED":
            errors.append(
                f"[{sid}] CONTROL scenario must use remediation_mode = 'NO_ACTION_EXPECTED', got '{rmode}'."
            )
        elif stype == "FAULT" and rmode == "NO_ACTION_EXPECTED":
            errors.append(
                f"[{sid}] FAULT scenario cannot use remediation_mode = 'NO_ACTION_EXPECTED'."
            )

        for list_field in ("expected_evidence", "unaffected_metrics"):
            if not _is_non_empty_list_of_text(scenario.get(list_field)):
                errors.append(f"[{sid}] '{list_field}' must be a non-empty list of strings.")

        exp_metrics = scenario.get("expected_metrics")
        if not isinstance(exp_metrics, list) or len(exp_metrics) == 0:
            errors.append(f"[{sid}] 'expected_metrics' must be a non-empty list.")
        else:
            for m_idx, metric_entry in enumerate(exp_metrics):
                if not isinstance(metric_entry, dict):
                    errors.append(f"[{sid}] expected_metrics[{m_idx}] must be a mapping.")
                    continue
                grp = metric_entry.get("group")
                if grp not in valid_dq_groups:
                    errors.append(
                        f"[{sid}] expected_metrics[{m_idx}].group '{grp}' is not a valid approved DQ group."
                    )
                else:
                    covered_groups.add(grp)
                    if sid == "F14" and grp == "GROUP_9_SIMULATED_FRESHNESS":
                        f14_covers_g9 = True
                if not _is_non_empty_text(metric_entry.get("metric")) or not _is_non_empty_text(
                    metric_entry.get("direction")
                ):
                    errors.append(
                        f"[{sid}] expected_metrics[{m_idx}] must include non-empty 'metric' and 'direction'."
                    )

        _validate_selection_strategy(sid, scenario.get("selection_strategy"), errors)
        _validate_isolation_requirement(sid, scenario.get("isolation_requirement"), errors)

    if fault_count != 14:
        errors.append(f"Expected exactly 14 FAULT scenarios, found {fault_count}.")
    if control_count != 5:
        errors.append(f"Expected exactly 5 CONTROL scenarios, found {control_count}.")

    missing_ids = [sid for sid in EXPECTED_SCENARIO_IDS if sid not in seen_ids]
    unexpected_ids = sorted(seen_ids - set(EXPECTED_SCENARIO_IDS))
    if missing_ids:
        errors.append(f"Missing required scenario IDs: {missing_ids}.")
    if unexpected_ids:
        errors.append(f"Unexpected scenario IDs present: {unexpected_ids}.")

    uncovered_groups = sorted(set(EXPECTED_DQ_GROUP_IDS.values()) - covered_groups)
    if uncovered_groups:
        errors.append(f"DQ metric groups lacking scenario coverage: {uncovered_groups}.")
    if not f14_covers_g9:
        errors.append("Scenario F14 must explicitly cover 'GROUP_9_SIMULATED_FRESHNESS'.")

    if errors:
        raise CatalogueValidationError(errors)

    return ValidationSummary(
        total_scenarios=len(scenarios),
        fault_count=fault_count,
        control_count=control_count,
        covered_dq_groups=tuple(sorted(covered_groups)),
    )


def validate_catalogue_file(path: Path = DEFAULT_CATALOGUE_PATH) -> ValidationSummary:
    """Load YAML from *path* and run full catalogue validation."""
    if not path.exists():
        raise CatalogueValidationError([f"Catalogue file not found: {path}"])

    try:
        raw_text = path.read_text(encoding="utf-8")
        data = yaml.safe_load(raw_text)
    except yaml.YAMLError as exc:
        raise CatalogueValidationError([f"Malformed YAML in {path}: {exc}"]) from exc

    return validate_catalogue_data(data)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate DriftMedic Phase 9 fault/control scenario YAML catalogue (offline)."
    )
    parser.add_argument(
        "--catalogue",
        type=Path,
        default=DEFAULT_CATALOGUE_PATH,
        help="Path to fault_scenarios.yaml",
    )
    args = parser.parse_args(argv)

    try:
        summary = validate_catalogue_file(args.catalogue)
    except CatalogueValidationError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    print(
        f"VALID: {args.catalogue} | scenarios={summary.total_scenarios} "
        f"(fault={summary.fault_count}, control={summary.control_count}) | "
        f"dq_groups_covered={len(summary.covered_dq_groups)}/9"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Offline unit tests for the Phase 9 fault/control scenario catalogue & validator.

All negative tests mutate deep-copied in-memory fixtures or temporary files; the
canonical catalogue at analytics/config/fault_scenarios.yaml is never altered.
"""

from __future__ import annotations

import copy
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from analytics.validate_fault_scenarios import (
    CatalogueValidationError,
    DEFAULT_CATALOGUE_PATH,
    main as validator_main,
    validate_catalogue_data,
    validate_catalogue_file,
)


@pytest.fixture()
def canonical_data() -> dict[str, Any]:
    raw_text = DEFAULT_CATALOGUE_PATH.read_text(encoding="utf-8")
    loaded = yaml.safe_load(raw_text)
    assert isinstance(loaded, dict)
    return loaded


def test_canonical_catalogue_is_valid() -> None:
    summary = validate_catalogue_file(DEFAULT_CATALOGUE_PATH)
    assert summary.total_scenarios == 19
    assert summary.fault_count == 14
    assert summary.control_count == 5
    assert len(summary.covered_dq_groups) == 9


def test_cli_returns_zero_for_canonical_catalogue(capsys: pytest.CaptureFixture[str]) -> None:
    exit_code = validator_main(["--catalogue", str(DEFAULT_CATALOGUE_PATH)])
    captured = capsys.readouterr()
    assert exit_code == 0
    assert "scenarios=19" in captured.out
    assert "fault=14, control=5" in captured.out
    assert "dq_groups_covered=9/9" in captured.out


def test_rejects_incorrect_total_scenario_count(canonical_data: dict[str, Any]) -> None:
    mutated = copy.deepcopy(canonical_data)
    mutated["scenarios"].pop()
    with pytest.raises(CatalogueValidationError) as exc_info:
        validate_catalogue_data(mutated)
    assert "Expected exactly 19 scenarios" in str(exc_info.value)


def test_rejects_duplicate_scenario_ids(canonical_data: dict[str, Any]) -> None:
    mutated = copy.deepcopy(canonical_data)
    mutated["scenarios"][1]["scenario_id"] = "F01"
    with pytest.raises(CatalogueValidationError) as exc_info:
        validate_catalogue_data(mutated)
    assert "Duplicate scenario_id 'F01'" in str(exc_info.value)


def test_rejects_missing_required_field(canonical_data: dict[str, Any]) -> None:
    mutated = copy.deepcopy(canonical_data)
    del mutated["scenarios"][0]["validation_oracle"]
    with pytest.raises(CatalogueValidationError) as exc_info:
        validate_catalogue_data(mutated)
    assert "[F01] missing or empty required field 'validation_oracle'" in str(exc_info.value)


def test_rejects_invalid_scenario_type(canonical_data: dict[str, Any]) -> None:
    mutated = copy.deepcopy(canonical_data)
    mutated["scenarios"][0]["scenario_type"] = "ANOMALY"
    with pytest.raises(CatalogueValidationError) as exc_info:
        validate_catalogue_data(mutated)
    assert "invalid scenario_type 'ANOMALY'" in str(exc_info.value)


def test_rejects_invalid_severity(canonical_data: dict[str, Any]) -> None:
    mutated = copy.deepcopy(canonical_data)
    mutated["scenarios"][0]["severity"] = "NONE"
    with pytest.raises(CatalogueValidationError) as exc_info:
        validate_catalogue_data(mutated)
    assert "invalid severity 'NONE'" in str(exc_info.value)


def test_rejects_invalid_remediation_mode(canonical_data: dict[str, Any]) -> None:
    mutated = copy.deepcopy(canonical_data)
    mutated["scenarios"][0]["remediation_mode"] = "AUTO_APPLY_PROD"
    with pytest.raises(CatalogueValidationError) as exc_info:
        validate_catalogue_data(mutated)
    assert "invalid remediation_mode 'AUTO_APPLY_PROD'" in str(exc_info.value)


def test_rejects_control_with_patch_remediation_mode(canonical_data: dict[str, Any]) -> None:
    mutated = copy.deepcopy(canonical_data)
    c01 = next(s for s in mutated["scenarios"] if s["scenario_id"] == "C01")
    c01["remediation_mode"] = "PATCH_CANDIDATE"
    with pytest.raises(CatalogueValidationError) as exc_info:
        validate_catalogue_data(mutated)
    assert "CONTROL scenario must use remediation_mode = 'NO_ACTION_EXPECTED'" in str(exc_info.value)


def test_rejects_missing_dq_metric_group_coverage(canonical_data: dict[str, Any]) -> None:
    mutated = copy.deepcopy(canonical_data)
    # Remove GROUP_2_EXACT_AND_OVERLAP_DUPLICATES from F03 so Group 2 has zero coverage.
    f03 = next(s for s in mutated["scenarios"] if s["scenario_id"] == "F03")
    f03["expected_metrics"] = [
        m for m in f03["expected_metrics"] if m["group"] != "GROUP_2_EXACT_AND_OVERLAP_DUPLICATES"
    ]
    with pytest.raises(CatalogueValidationError) as exc_info:
        validate_catalogue_data(mutated)
    assert "GROUP_2_EXACT_AND_OVERLAP_DUPLICATES" in str(exc_info.value)


def test_rejects_invalid_dq_group_reference(canonical_data: dict[str, Any]) -> None:
    mutated = copy.deepcopy(canonical_data)
    mutated["scenarios"][0]["expected_metrics"].append(
        {"group": "GROUP_99_NONEXISTENT", "metric": "foo", "direction": "INCREASE"}
    )
    with pytest.raises(CatalogueValidationError) as exc_info:
        validate_catalogue_data(mutated)
    assert "GROUP_99_NONEXISTENT" in str(exc_info.value)


def test_rejects_missing_or_unsafe_isolation_requirement(canonical_data: dict[str, Any]) -> None:
    mutated = copy.deepcopy(canonical_data)
    mutated["scenarios"][0]["isolation_requirement"]["mutates_production_or_clean_dev"] = True
    del mutated["scenarios"][1]["isolation_requirement"]
    with pytest.raises(CatalogueValidationError) as exc_info:
        validate_catalogue_data(mutated)
    msg = str(exc_info.value)
    assert "mutates_production_or_clean_dev must be boolean false" in msg
    assert "[F02] missing or empty required field 'isolation_requirement'" in msg


def test_rejects_incomplete_deterministic_selection_metadata(canonical_data: dict[str, Any]) -> None:
    mutated = copy.deepcopy(canonical_data)
    f06 = next(s for s in mutated["scenarios"] if s["scenario_id"] == "F06")
    f06["selection_strategy"]["expected_selected_count"] = "SOME_ROWS"
    f06["selection_strategy"]["ordering_key"] = "N/A"
    with pytest.raises(CatalogueValidationError) as exc_info:
        validate_catalogue_data(mutated)
    msg = str(exc_info.value)
    assert "expected_selected_count must be a positive integer" in msg
    assert "ordering_key must specify deterministic ordering" in msg


def test_handles_malformed_yaml_and_cli_nonzero_exit(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bad_yaml = tmp_path / "malformed.yaml"
    bad_yaml.write_text("scenarios:\n  - scenario_id: [unclosed\n", encoding="utf-8")

    with pytest.raises(CatalogueValidationError) as exc_info:
        validate_catalogue_file(bad_yaml)
    assert "Malformed YAML" in str(exc_info.value)

    exit_code = validator_main(["--catalogue", str(bad_yaml)])
    captured = capsys.readouterr()
    assert exit_code == 1
    assert "Malformed YAML" in captured.err

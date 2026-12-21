"""Catalogue loader and deterministic definition fingerprinting for Phase 10."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import yaml

from analytics.fault_injection.models import FaultInjectionError, ScenarioDefinition
from analytics.validate_fault_scenarios import (
    CatalogueValidationError,
    DEFAULT_CATALOGUE_PATH,
    validate_catalogue_data,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CLASSIFICATION_YAML = REPO_ROOT / "analytics" / "config" / "stockcode_classification.yaml"
DEFAULT_CALENDAR_SEED_CSV = REPO_ROOT / "analytics" / "dbt" / "seeds" / "trading_calendar_exceptions.csv"


def canonical_sha256(payload: Any) -> str:
    """Return deterministic SHA-256 hex digest of a JSON-serializable object."""
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


class CatalogueManager:
    """Loads, validates, queries, and fingerprints the Phase 9 scenario catalogue."""

    def __init__(self, catalogue_path: Path = DEFAULT_CATALOGUE_PATH) -> None:
        self.catalogue_path = Path(catalogue_path).resolve()
        self._raw_data: dict[str, Any] = {}
        self._scenarios: dict[str, ScenarioDefinition] = {}
        self.load()

    def load(self) -> None:
        if not self.catalogue_path.is_file():
            raise FaultInjectionError(f"Scenario catalogue not found: {self.catalogue_path}")
        try:
            data = yaml.safe_load(self.catalogue_path.read_text(encoding="utf-8"))
        except yaml.YAMLError as exc:
            raise FaultInjectionError(f"Malformed catalogue YAML at {self.catalogue_path}: {exc}") from exc

        try:
            validate_catalogue_data(data)
        except CatalogueValidationError as exc:
            raise FaultInjectionError(str(exc)) from exc

        self._raw_data = data
        self._scenarios = {
            entry["scenario_id"]: ScenarioDefinition(
                scenario_id=entry["scenario_id"],
                scenario_name=entry["scenario_name"],
                scenario_type=entry["scenario_type"],
                fault_family=entry["fault_family"],
                injection_layer=entry["injection_layer"],
                target_component=entry["target_component"],
                injection_mechanism=entry["injection_mechanism"],
                selection_strategy=entry["selection_strategy"],
                ground_truth_label=entry["ground_truth_label"],
                expected_root_cause=entry["expected_root_cause"],
                expected_evidence=list(entry["expected_evidence"]),
                expected_metrics=list(entry["expected_metrics"]),
                unaffected_metrics=list(entry["unaffected_metrics"]),
                expected_business_impact=entry["expected_business_impact"],
                expected_diagnosis=entry["expected_diagnosis"],
                expected_safe_remediation=entry["expected_safe_remediation"],
                remediation_mode=entry["remediation_mode"],
                severity=entry["severity"],
                reproducibility=entry["reproducibility"],
                validation_oracle=entry["validation_oracle"],
                isolation_requirement=dict(entry["isolation_requirement"]),
                confidence_criteria=entry.get("confidence_criteria", ""),
                raw_definition=dict(entry),
            )
            for entry in data["scenarios"]
        }

    @property
    def raw_data(self) -> dict[str, Any]:
        return self._raw_data

    @property
    def reference_trading_day(self) -> dict[str, Any]:
        return dict(self._raw_data.get("reference_trading_day", {}))

    @property
    def simulated_replay_contract(self) -> dict[str, Any]:
        return dict(self._raw_data.get("simulated_replay_metadata_contract", {}))

    def get(self, scenario_id: str) -> ScenarioDefinition:
        normalized = scenario_id.strip().upper()
        if normalized not in self._scenarios:
            raise FaultInjectionError(
                f"Unknown scenario_id '{scenario_id}'. Valid IDs: {', '.join(self._scenarios.keys())}"
            )
        return self._scenarios[normalized]

    def list_scenarios(
        self,
        *,
        scenario_type: str | None = None,
        injection_layer: str | None = None,
        fault_family: str | None = None,
    ) -> list[ScenarioDefinition]:
        items = list(self._scenarios.values())
        if scenario_type:
            st = scenario_type.strip().upper()
            items = [s for s in items if s.scenario_type == st]
        if injection_layer:
            il = injection_layer.strip().lower()
            items = [s for s in items if s.injection_layer.lower() == il]
        if fault_family:
            ff = fault_family.strip().lower()
            items = [s for s in items if ff in s.fault_family.lower()]
        return items

    def scenario_definition_fingerprint(self, scenario_id: str) -> str:
        scenario = self.get(scenario_id)
        return canonical_sha256(scenario.raw_definition)

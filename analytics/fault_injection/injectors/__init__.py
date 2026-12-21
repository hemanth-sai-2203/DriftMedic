"""Injector registry mapping F01-F14 and C01-C05 to their deterministic implementations."""

from __future__ import annotations

from typing import Callable

from analytics.fault_injection.baseline import BaselineBundle
from analytics.fault_injection.injectors.ingestion import (
    run_f01_missing_batch,
    run_f02_truncated_source_file,
    run_f03_duplicate_batch_replay,
)
from analytics.fault_injection.injectors.intermediate import (
    run_c04_legitimate_calendar_closures,
    run_c05_partial_boundary_day,
    run_f10_sql_join_fanout,
    run_f11_over_filtering,
)
from analytics.fault_injection.injectors.raw import run_f06_customer_id_completeness
from analytics.fault_injection.injectors.replay import run_f14_delayed_ingestion
from analytics.fault_injection.injectors.source import (
    run_f04_breaking_schema_drift,
    run_f05_numeric_type_drift,
)
from analytics.fault_injection.injectors.staging import (
    run_c01_expected_customer_id_missingness,
    run_c02_legitimate_negative_quantities,
    run_c03_legitimate_repeated_pairs,
    run_f07_unknown_stockcode_leakage,
    run_f08_unit_price_scale,
    run_f09_compensating_qty_price,
    run_f12_event_date_shift,
    run_f13_classification_precedence,
)
from analytics.fault_injection.models import FaultInjectionError, InjectorOutput, IsolationContext, ScenarioDefinition

InjectorCallable = Callable[[ScenarioDefinition, IsolationContext, BaselineBundle], InjectorOutput]

INJECTOR_REGISTRY: dict[str, InjectorCallable] = {
    "F01": run_f01_missing_batch,
    "F02": run_f02_truncated_source_file,
    "F03": run_f03_duplicate_batch_replay,
    "F04": run_f04_breaking_schema_drift,
    "F05": run_f05_numeric_type_drift,
    "F06": run_f06_customer_id_completeness,
    "F07": run_f07_unknown_stockcode_leakage,
    "F08": run_f08_unit_price_scale,
    "F09": run_f09_compensating_qty_price,
    "F10": run_f10_sql_join_fanout,
    "F11": run_f11_over_filtering,
    "F12": run_f12_event_date_shift,
    "F13": run_f13_classification_precedence,
    "F14": run_f14_delayed_ingestion,
    "C01": run_c01_expected_customer_id_missingness,
    "C02": run_c02_legitimate_negative_quantities,
    "C03": run_c03_legitimate_repeated_pairs,
    "C04": run_c04_legitimate_calendar_closures,
    "C05": run_c05_partial_boundary_day,
}


def get_injector(scenario_id: str) -> InjectorCallable:
    sid = scenario_id.strip().upper()
    if sid not in INJECTOR_REGISTRY:
        raise FaultInjectionError(f"No injector registered for scenario '{scenario_id}'.")
    return INJECTOR_REGISTRY[sid]

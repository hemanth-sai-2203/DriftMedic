"""Intermediate & Mart fault/control injectors: F10, F11, C04, C05."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from analytics.fault_injection.baseline import (
    BaselineBundle,
    compute_return_kpis,
    compute_valid_sale_kpis,
)
from analytics.fault_injection.injectors.common import (
    row_identifier,
    strip_enrichment,
    write_json_artifact,
    write_jsonl_gz_artifact,
)
from analytics.fault_injection.models import InjectorOutput, IsolationContext, ScenarioDefinition


def run_f10_sql_join_fanout(
    scenario: ScenarioDefinition,
    context: IsolationContext,
    bundle: BaselineBundle,
) -> InjectorOutput:
    """F10: Reproduce 2x SQL join fan-out on 2011-10-12 VALID_SALE lines."""
    oct12_valid = [
        r for r in bundle.canonical_rows
        if r.get("_event_date") == "2011-10-12" and r.get("_record_class") == "VALID_SALE"
    ]
    kpis_before = compute_valid_sale_kpis(oct12_valid)

    fanout_rows: list[dict[str, Any]] = []
    for r in oct12_valid:
        for copy_idx in (1, 2):
            m = strip_enrichment(r)
            m["_fanout_join_key_copy"] = copy_idx
            m["_invoice_normalized"] = r["_invoice_normalized"]
            fanout_rows.append(m)

    kpis_after = compute_valid_sale_kpis(fanout_rows)
    gz_art = write_jsonl_gz_artifact(
        path=context.workspace_dir / "f10_join_fanout_2x.jsonl.gz",
        rows=fanout_rows,
        artifact_role="join_fanout_intermediate_output",
    )

    oracle_passed = (
        len(oct12_valid) == 1995
        and kpis_after["transaction_line_count"] == 3990
        and kpis_after["gross_quantity_sold"] == 35180
        and Decimal(kpis_after["gross_merchandise_sales"]) == Decimal("61525.760")
        and kpis_after["invoice_count"] == 86
        and kpis_after["average_selling_price"] == kpis_before["average_selling_price"]
    )

    return InjectorOutput(
        selected_record_count=len(oct12_valid),
        selected_record_identifiers=[row_identifier(r) for r in oct12_valid],
        injection_parameters={"fanout_factor": 2, "event_date": "2011-10-12"},
        injection_operations=[
            {"operation": "non_unique_lookup_join_2x", "input_lines": len(oct12_valid), "output_lines": len(fanout_rows)}
        ],
        output_artifacts=[gz_art],
        pre_injection_metrics=kpis_before,
        post_injection_metrics=kpis_after,
        expected_outcome={"transaction_line_count": 3990, "invoice_count": 86, "gross_merchandise_sales": "61525.760"},
        validation_results={
            "oracle_passed": oracle_passed,
            "checks": {
                "lines_doubled_to_3990": kpis_after["transaction_line_count"] == 3990,
                "invoice_count_constant_86": kpis_after["invoice_count"] == 86,
                "gross_sales_doubled_to_61525_760": Decimal(kpis_after["gross_merchandise_sales"]) == Decimal("61525.760"),
                "asp_unchanged": kpis_after["average_selling_price"] == kpis_before["average_selling_price"],
            },
        },
    )


def run_f11_over_filtering(
    scenario: ScenarioDefinition,
    context: IsolationContext,
    bundle: BaselineBundle,
) -> InjectorOutput:
    """F11: Reproduce erroneous customer_id IS NOT NULL filter on canonical VALID_SALE."""
    all_valid_sales = [r for r in bundle.canonical_rows if r.get("_record_class") == "VALID_SALE"]
    retained_sales = [r for r in all_valid_sales if r.get("Customer ID") is not None]
    dropped_sales = [r for r in all_valid_sales if r.get("Customer ID") is None]

    kpis_before = compute_valid_sale_kpis(all_valid_sales)
    kpis_after = compute_valid_sale_kpis(retained_sales)

    summary_payload = {
        "canonical_valid_sale_total": len(all_valid_sales),
        "retained_rows": len(retained_sales),
        "dropped_rows": len(dropped_sales),
        "pre_injection_kpis": kpis_before,
        "post_injection_kpis": kpis_after,
    }
    summary_art = write_json_artifact(
        path=context.workspace_dir / "f11_over_filtering_summary.json",
        payload=summary_payload,
        artifact_role="over_filtering_reconciliation",
        record_count=len(dropped_sales),
    )

    oracle_passed = (
        len(all_valid_sales) == 1_003_134
        and len(retained_sales) == 776_498
        and len(dropped_sales) == 226_636
        and Decimal(kpis_after["gross_merchandise_sales"]) < Decimal(kpis_before["gross_merchandise_sales"])
    )

    return InjectorOutput(
        selected_record_count=len(dropped_sales),
        selected_record_identifiers=[row_identifier(r) for r in dropped_sales],
        injection_parameters={"erroneous_filter": "customer_id IS NOT NULL"},
        injection_operations=[
            {
                "operation": "apply_customer_id_not_null_filter",
                "retained_rows": len(retained_sales),
                "dropped_rows": len(dropped_sales),
            }
        ],
        output_artifacts=[summary_art],
        pre_injection_metrics=kpis_before,
        post_injection_metrics=kpis_after,
        expected_outcome={"retained_rows": 776498, "dropped_rows": 226636},
        validation_results={
            "oracle_passed": oracle_passed,
            "checks": {
                "canonical_valid_sale_1003134": len(all_valid_sales) == 1_003_134,
                "retained_776498": len(retained_sales) == 776_498,
                "dropped_226636": len(dropped_sales) == 226_636,
                "gross_sales_understated": Decimal(kpis_after["gross_merchandise_sales"]) < Decimal(kpis_before["gross_merchandise_sales"]),
            },
        },
    )


def run_c04_legitimate_calendar_closures(
    scenario: ScenarioDefinition,
    context: IsolationContext,
    bundle: BaselineBundle,
) -> InjectorOutput:
    """C04: Control verifying 135 legitimate closures and special Saturday 2009-12-05."""
    active_dates = {r["_event_date"] for r in bundle.canonical_rows}
    cur_date = date(2009, 12, 1)
    end_date = date(2011, 12, 9)

    closed_days: list[str] = []
    unexpected_empty_trading_days: list[str] = []
    while cur_date <= end_date:
        ds = cur_date.isoformat()
        exc = bundle.calendar_exceptions.get(ds)
        if exc is not None:
            is_expected = exc["is_expected_trading_day"].lower() == "true"
        else:
            is_expected = cur_date.isoweekday() != 6  # Saturdays non-trading unless exception
        if not is_expected:
            closed_days.append(ds)
        elif ds not in active_dates:
            unexpected_empty_trading_days.append(ds)
        cur_date += timedelta(days=1)

    sat_2009_12_05 = [
        r for r in bundle.canonical_rows
        if r.get("_event_date") == "2009-12-05" and r.get("_record_class") == "VALID_SALE"
    ]
    sat_kpis = compute_valid_sale_kpis(sat_2009_12_05)

    report = {
        "total_calendar_days": 739,
        "closed_days_count": len(closed_days),
        "expected_trading_days_count": 739 - len(closed_days),
        "missing_expected_trading_days": unexpected_empty_trading_days,
        "special_saturday_2009_12_05_kpis": sat_kpis,
    }
    art = write_json_artifact(
        path=context.workspace_dir / "c04_calendar_closures_control.json",
        payload=report,
        artifact_role="control_verification_report",
        record_count=len(closed_days) + 1,
    )
    oracle_passed = (
        len(closed_days) == 135
        and len(unexpected_empty_trading_days) == 0
        and Decimal(sat_kpis["gross_merchandise_sales"]) == Decimal("9803.050")
    )
    return InjectorOutput(
        selected_record_count=len(closed_days) + 1,
        selected_record_identifiers=[],
        injection_parameters={"control_operation": "no_op_calendar_verification"},
        injection_operations=[{"operation": "verify_calendar_closures_and_special_saturday", "mutations": 0}],
        output_artifacts=[art],
        pre_injection_metrics=report,
        post_injection_metrics=report,
        expected_outcome={"incident_expected": False, "closed_days_count": 135, "special_sat_gross": "9803.050"},
        validation_results={
            "oracle_passed": oracle_passed,
            "checks": {
                "closed_days_135": len(closed_days) == 135,
                "missing_trading_days_0": len(unexpected_empty_trading_days) == 0,
                "special_saturday_9803_050": Decimal(sat_kpis["gross_merchandise_sales"]) == Decimal("9803.050"),
            },
        },
    )


def run_c05_partial_boundary_day(
    scenario: ScenarioDefinition,
    context: IsolationContext,
    bundle: BaselineBundle,
) -> InjectorOutput:
    """C05: Control verifying partial boundary day 2011-12-09 preservation & non-comparability."""
    exc = bundle.calendar_exceptions["2011-12-09"]
    boundary_rows = [r for r in bundle.canonical_rows if r.get("_event_date") == "2011-12-09"]
    sales_rows = [r for r in boundary_rows if r["_record_class"] == "VALID_SALE"]
    return_rows = [r for r in boundary_rows if r["_record_class"] == "CANCELLATION_RETURN"]

    sales_kpis = compute_valid_sale_kpis(sales_rows)
    return_kpis = compute_return_kpis(return_rows)
    net_sales = (Decimal(sales_kpis["gross_merchandise_sales"]) - Decimal(return_kpis["return_value"])).quantize(Decimal("0.001"))

    report = {
        "date_day": "2011-12-09",
        "closure_status": exc["closure_status"],
        "is_partial_boundary_day": exc["is_partial_boundary_day"].lower() == "true",
        "is_full_day_comparable": exc["is_full_day_comparable"].lower() == "true",
        "staged_row_count": len(boundary_rows),
        "net_merchandise_sales": str(net_sales),
        **sales_kpis,
        **return_kpis,
    }
    art = write_json_artifact(
        path=context.workspace_dir / "c05_partial_boundary_control.json",
        payload=report,
        artifact_role="control_verification_report",
        record_count=len(boundary_rows),
    )
    oracle_passed = (
        report["is_partial_boundary_day"] is True
        and report["is_full_day_comparable"] is False
        and Decimal(report["gross_merchandise_sales"]) == Decimal("198094.640")
        and Decimal(report["net_merchandise_sales"]) == Decimal("29530.260")
    )
    return InjectorOutput(
        selected_record_count=1,
        selected_record_identifiers=[],
        injection_parameters={"control_operation": "no_op_partial_boundary_verification"},
        injection_operations=[{"operation": "verify_2011_12_09_partial_boundary", "mutations": 0}],
        output_artifacts=[art],
        pre_injection_metrics=report,
        post_injection_metrics=report,
        expected_outcome={"incident_expected": False, "is_full_day_comparable": False},
        validation_results={
            "oracle_passed": oracle_passed,
            "checks": {
                "is_partial_boundary_day_true": report["is_partial_boundary_day"] is True,
                "is_full_day_comparable_false": report["is_full_day_comparable"] is False,
                "gross_sales_198094_640": Decimal(report["gross_merchandise_sales"]) == Decimal("198094.640"),
                "net_sales_29530_260": Decimal(report["net_merchandise_sales"]) == Decimal("29530.260"),
            },
        },
    )

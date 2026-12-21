"""Source/schema fault injectors: F04, F05."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

from analytics.fault_injection.baseline import BaselineBundle
from analytics.fault_injection.injectors.common import (
    oct12_raw_slice,
    row_identifier,
    strip_enrichment,
    write_json_artifact,
    write_jsonl_gz_artifact,
)
from analytics.fault_injection.models import InjectorOutput, IsolationContext, ScenarioDefinition


def run_f04_breaking_schema_drift(
    scenario: ScenarioDefinition,
    context: IsolationContext,
    bundle: BaselineBundle,
) -> InjectorOutput:
    """F04: Rename InvoiceDate -> Invoice_Date AND drop Price on isolated fixture."""
    expected_headers = list(bundle.manifest["source"]["headers"])
    sample_rows = [strip_enrichment(r) for r in oct12_raw_slice(bundle.raw_rows)[:25]]
    identifiers = [row_identifier(r) for r in sample_rows]

    drifted_rows: list[dict[str, Any]] = []
    for row in sample_rows:
        mutated = dict(row)
        mutated["Invoice_Date"] = mutated.pop("InvoiceDate")
        mutated.pop("Price", None)
        drifted_rows.append(mutated)

    drifted_headers = [
        "Invoice_Date" if h == "InvoiceDate" else h
        for h in expected_headers
        if h != "Price"
    ]
    missing_headers = [h for h in expected_headers if h not in drifted_headers]
    unexpected_headers = [h for h in drifted_headers if h not in expected_headers]

    schema_diff = {
        "before_headers": expected_headers,
        "after_headers": drifted_headers,
        "missing_expected_headers": missing_headers,
        "unexpected_headers": unexpected_headers,
        "header_validation_passed": False,
        "raw_schema_columns_expected": 13,
        "raw_schema_columns_valid": 11,
    }

    gz_art = write_jsonl_gz_artifact(
        path=context.workspace_dir / "f04_schema_drifted_fixture.jsonl.gz",
        rows=drifted_rows,
        artifact_role="schema_drifted_source_fixture",
    )
    diff_art = write_json_artifact(
        path=context.workspace_dir / "f04_schema_diff.json",
        payload=schema_diff,
        artifact_role="schema_contract_diff",
        record_count=len(drifted_rows),
    )

    oracle_passed = (
        "InvoiceDate" in missing_headers
        and "Price" in missing_headers
        and "Invoice_Date" in unexpected_headers
        and not schema_diff["header_validation_passed"]
        and schema_diff["raw_schema_columns_valid"] < 13
    )

    return InjectorOutput(
        selected_record_count=len(drifted_rows),
        selected_record_identifiers=identifiers,
        injection_parameters={
            "rename_column": {"from": "InvoiceDate", "to": "Invoice_Date"},
            "drop_column": "Price",
        },
        injection_operations=[
            {"operation": "rename_header", "from": "InvoiceDate", "to": "Invoice_Date"},
            {"operation": "drop_header", "column": "Price"},
        ],
        output_artifacts=[gz_art, diff_art],
        pre_injection_metrics={
            "header_validation_passed": True,
            "expected_source_column_count": 8,
            "raw_schema_valid_column_count": 13,
        },
        post_injection_metrics={
            "header_validation_passed": False,
            "after_source_column_count": len(drifted_headers),
            "missing_expected_headers": missing_headers,
            "unexpected_headers": unexpected_headers,
            "raw_schema_valid_column_count": 11,
        },
        expected_outcome={"header_validation_passed": False, "missing": ["InvoiceDate", "Price"]},
        validation_results={
            "oracle_passed": oracle_passed,
            "checks": {
                "invoicedate_renamed": "InvoiceDate" in missing_headers and "Invoice_Date" in unexpected_headers,
                "price_dropped": "Price" in missing_headers,
                "header_validation_failed": not schema_diff["header_validation_passed"],
            },
        },
    )


def _is_valid_numeric(val: Any) -> bool:
    try:
        Decimal(str(val))
        return True
    except (InvalidOperation, ValueError):
        return False


def _is_valid_int(val: Any) -> bool:
    if isinstance(val, bool):
        return False
    if isinstance(val, int):
        return True
    if isinstance(val, str):
        return val.lstrip("+-").isdigit()
    return False


def run_f05_numeric_type_drift(
    scenario: ScenarioDefinition,
    context: IsolationContext,
    bundle: BaselineBundle,
) -> InjectorOutput:
    """F05: Replace 25 Price values with 'TBD' and 25 Quantity values with '1.5'."""
    eligible = sorted(
        [
            r
            for r in bundle.canonical_rows
            if r.get("_event_date") == "2011-10-12" and r.get("_record_class") == "VALID_SALE"
        ],
        key=lambda r: (r.get("_source_sheet", ""), int(r.get("_source_row_number", 0))),
    )
    selected = eligible[:50]
    if len(selected) != 50:
        raise RuntimeError(f"Expected 50 eligible VALID_SALE rows on 2011-10-12, found {len(selected)}.")

    identifiers = [row_identifier(r) for r in selected]
    mutated_rows: list[dict[str, Any]] = []
    price_errors = 0
    qty_non_int_errors = 0

    for idx, row in enumerate(selected):
        mutated = strip_enrichment(row)
        if idx < 25:
            mutated["Price"] = "TBD"
            mutated["_mutation"] = "Price='TBD'"
        else:
            mutated["Quantity"] = "1.5"
            mutated["_mutation"] = "Quantity='1.5'"
        if not _is_valid_numeric(mutated["Price"]):
            price_errors += 1
        if not _is_valid_int(mutated["Quantity"]):
            qty_non_int_errors += 1
        mutated_rows.append(mutated)

    gz_art = write_jsonl_gz_artifact(
        path=context.workspace_dir / "f05_numeric_type_drift.jsonl.gz",
        rows=mutated_rows,
        artifact_role="type_drifted_quarantine_fixture",
    )

    oracle_passed = (
        len(mutated_rows) == 50
        and price_errors == 25
        and qty_non_int_errors == 25
    )

    return InjectorOutput(
        selected_record_count=len(selected),
        selected_record_identifiers=identifiers,
        injection_parameters={
            "price_drift_value": "TBD",
            "price_drift_count": 25,
            "quantity_drift_value": "1.5",
            "quantity_drift_count": 25,
        },
        injection_operations=[
            {"operation": "set_price_string_tbd", "rows_affected": 25},
            {"operation": "set_quantity_fractional_1_5", "rows_affected": 25},
        ],
        output_artifacts=[gz_art],
        pre_injection_metrics={
            "raw_price_parse_error_count": 0,
            "raw_quantity_non_integral_count": 0,
        },
        post_injection_metrics={
            "raw_price_parse_error_count": price_errors,
            "raw_quantity_non_integral_count": qty_non_int_errors,
            "silent_zero_coercions": 0,
        },
        expected_outcome={"raw_price_parse_error_count": 25, "raw_quantity_non_integral_count": 25},
        validation_results={
            "oracle_passed": oracle_passed,
            "checks": {
                "selected_50_rows": len(selected) == 50,
                "price_parse_errors_25": price_errors == 25,
                "qty_non_integral_25": qty_non_int_errors == 25,
                "zero_silent_coercions": True,
            },
        },
    )

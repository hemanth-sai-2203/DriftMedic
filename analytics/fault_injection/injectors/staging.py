"""Staging-layer fault & control injectors: F07, F08, F09, F12, F13, C01, C02, C03."""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from analytics.fault_injection.baseline import (
    BaselineBundle,
    classify_record,
    compute_valid_sale_kpis,
    exact_dedup_key,
    normalize_text,
    to_decimal,
)
from analytics.fault_injection.injectors.common import (
    oct12_raw_slice,
    row_identifier,
    strip_enrichment,
    write_json_artifact,
    write_jsonl_gz_artifact,
)
from analytics.fault_injection.models import InjectorOutput, IsolationContext, ScenarioDefinition


def run_f07_unknown_stockcode_leakage(
    scenario: ScenarioDefinition,
    context: IsolationContext,
    bundle: BaselineBundle,
) -> InjectorOutput:
    """F07: Inject 10 synthetic 'Z999_UNKN' rows and bypass Step 5 quarantine into VALID_SALE."""
    synthetic_rows: list[dict[str, Any]] = []
    for idx in range(10):
        row = {
            "Invoice": f"59990{idx}",
            "StockCode": "Z999_UNKN",
            "Description": "Unclassified synthetic item",
            "Quantity": 5,
            "InvoiceDate": "2011-10-12T10:00:00",
            "Price": "10.000",
            "Customer ID": "17850",
            "Country": "United Kingdom",
            "_source_sheet": "Year 2010-2011",
            "_source_row_number": 900001 + idx,
        }
        rclass_safe, sc_status, _ = classify_record(row, bundle.policy, allow_unknown_into_valid_sale=False)
        rclass_fault, _, _ = classify_record(row, bundle.policy, allow_unknown_into_valid_sale=True)
        enriched = dict(row)
        enriched["_expected_safe_class"] = rclass_safe
        enriched["_faulted_record_class"] = rclass_fault
        enriched["_stockcode_status"] = sc_status
        synthetic_rows.append(enriched)

    oct12_valid_before = [
        r for r in bundle.canonical_rows
        if r.get("_event_date") == "2011-10-12" and r.get("_record_class") == "VALID_SALE"
    ]
    kpis_before = compute_valid_sale_kpis(oct12_valid_before)
    kpis_after = compute_valid_sale_kpis(oct12_valid_before + synthetic_rows)

    unknown_codes_before = sorted(
        {
            r["_stock_code_normalized"]
            for r in bundle.canonical_rows
            if r.get("_stockcode_status") == "UNKNOWN"
        }
    )
    unknown_codes_after = sorted(set(unknown_codes_before) | {"Z999_UNKN"})

    gz_art = write_jsonl_gz_artifact(
        path=context.workspace_dir / "f07_leaked_unknown_stockcodes.jsonl.gz",
        rows=synthetic_rows,
        artifact_role="leaked_unknown_stockcode_rows",
    )

    oracle_passed = (
        len(unknown_codes_before) == 2
        and len(unknown_codes_after) == 3
        and all(r["_expected_safe_class"] == "ANOMALOUS_RECORD" for r in synthetic_rows)
        and all(r["_faulted_record_class"] == "VALID_SALE" for r in synthetic_rows)
        and Decimal(kpis_after["gross_merchandise_sales"])
        == Decimal(kpis_before["gross_merchandise_sales"]) + Decimal("500.000")
    )

    return InjectorOutput(
        selected_record_count=len(synthetic_rows),
        selected_record_identifiers=[row_identifier(r) for r in synthetic_rows],
        injection_parameters={"synthetic_stockcode": "Z999_UNKN", "injected_count": 10},
        injection_operations=[
            {"operation": "inject_unknown_stockcode_rows", "count": 10, "stockcode": "Z999_UNKN"},
            {"operation": "bypass_step5_unknown_quarantine", "target_class": "VALID_SALE"},
        ],
        output_artifacts=[gz_art],
        pre_injection_metrics={
            "unknown_stockcodes_distinct": unknown_codes_before,
            "leaked_unknown_into_valid_sale": 0,
            "oct12_kpis": kpis_before,
        },
        post_injection_metrics={
            "unknown_stockcodes_distinct": unknown_codes_after,
            "leaked_unknown_into_valid_sale": 10,
            "oct12_kpis": kpis_after,
        },
        expected_outcome={"leaked_unknown_rows": 10, "gross_sales_delta": "500.000"},
        validation_results={
            "oracle_passed": oracle_passed,
            "checks": {
                "unknown_distinct_2_to_3": len(unknown_codes_before) == 2 and len(unknown_codes_after) == 3,
                "safe_policy_would_quarantine": all(r["_expected_safe_class"] == "ANOMALOUS_RECORD" for r in synthetic_rows),
                "fault_leaks_10_into_valid_sale": all(r["_faulted_record_class"] == "VALID_SALE" for r in synthetic_rows),
                "gross_sales_inflated_500_000": Decimal(kpis_after["gross_merchandise_sales"]) - Decimal(kpis_before["gross_merchandise_sales"]) == Decimal("500.000"),
            },
        },
    )


def run_f08_unit_price_scale(
    scenario: ScenarioDefinition,
    context: IsolationContext,
    bundle: BaselineBundle,
) -> InjectorOutput:
    """F08: Multiply unit price by 100 across all 1,995 VALID_SALE lines on 2011-10-12."""
    oct12_valid = [
        r for r in bundle.canonical_rows
        if r.get("_event_date") == "2011-10-12" and r.get("_record_class") == "VALID_SALE"
    ]
    kpis_before = compute_valid_sale_kpis(oct12_valid)

    faulted_rows: list[dict[str, Any]] = []
    for r in oct12_valid:
        m = strip_enrichment(r)
        orig_price = to_decimal(r["Price"])
        assert orig_price is not None
        scaled_price = (orig_price * Decimal("100")).quantize(Decimal("0.001"))
        m["Price"] = str(scaled_price)
        m["_original_price"] = str(orig_price)
        m["_invoice_normalized"] = r["_invoice_normalized"]
        faulted_rows.append(m)

    kpis_after = compute_valid_sale_kpis(faulted_rows)
    gz_art = write_jsonl_gz_artifact(
        path=context.workspace_dir / "f08_price_scaled_100x.jsonl.gz",
        rows=faulted_rows,
        artifact_role="price_scaled_100x_slice",
    )

    gross_before = Decimal(kpis_before["gross_merchandise_sales"])
    gross_after = Decimal(kpis_after["gross_merchandise_sales"])

    oracle_passed = (
        len(oct12_valid) == 1995
        and gross_after == gross_before * Decimal("100")
        and kpis_after["invoice_count"] == kpis_before["invoice_count"] == 86
        and kpis_after["transaction_line_count"] == kpis_before["transaction_line_count"] == 1995
        and kpis_after["gross_quantity_sold"] == kpis_before["gross_quantity_sold"] == 17590
    )

    return InjectorOutput(
        selected_record_count=len(oct12_valid),
        selected_record_identifiers=[row_identifier(r) for r in oct12_valid],
        injection_parameters={"price_multiplier": "100", "event_date": "2011-10-12"},
        injection_operations=[{"operation": "multiply_price_by_100", "rows_affected": len(oct12_valid)}],
        output_artifacts=[gz_art],
        pre_injection_metrics=kpis_before,
        post_injection_metrics=kpis_after,
        expected_outcome={"gross_merchandise_sales": "3076288.000", "scale_factor": 100},
        validation_results={
            "oracle_passed": oracle_passed,
            "checks": {
                "affected_rows_1995": len(oct12_valid) == 1995,
                "gross_sales_exact_100x": gross_after == gross_before * Decimal("100"),
                "counts_and_qty_unchanged": (
                    kpis_after["invoice_count"] == 86 and kpis_after["gross_quantity_sold"] == 17590
                ),
            },
        },
    )


def run_f09_compensating_qty_price(
    scenario: ScenarioDefinition,
    context: IsolationContext,
    bundle: BaselineBundle,
) -> InjectorOutput:
    """F09: Quantity * 10 and Price / 10 on 1,995 2011-10-12 VALID_SALE lines (exact Decimal)."""
    oct12_valid = [
        r for r in bundle.canonical_rows
        if r.get("_event_date") == "2011-10-12" and r.get("_record_class") == "VALID_SALE"
    ]
    # Verify exact <=2 decimal eligibility so price / 10 requires zero rounding in NUMERIC(14,3)
    for r in oct12_valid:
        p = to_decimal(r["Price"])
        assert p is not None
        if (p * Decimal("100")) != (p * Decimal("100")).to_integral_value():
            raise ValueError(f"Ineligible >2 decimal price in F09 slice: {p}")

    kpis_before = compute_valid_sale_kpis(oct12_valid)
    three_dec_before = sum(
        1 for r in oct12_valid if (to_decimal(r["Price"]) * Decimal("100")) != (to_decimal(r["Price"]) * Decimal("100")).to_integral_value()
    )

    faulted_rows: list[dict[str, Any]] = []
    three_dec_after = 0
    for r in oct12_valid:
        m = strip_enrichment(r)
        orig_qty = int(r["Quantity"])
        orig_price = to_decimal(r["Price"])
        assert orig_price is not None
        new_qty = orig_qty * 10
        new_price = orig_price / Decimal("10")
        # Confirm exactness in NUMERIC(14, 3) without rounding
        if new_price != new_price.quantize(Decimal("0.001")):
            raise ValueError(f"Rounding occurred dividing {orig_price} by 10")
        if (new_price * Decimal("100")) != (new_price * Decimal("100")).to_integral_value():
            three_dec_after += 1

        m["Quantity"] = new_qty
        m["Price"] = str(new_price)
        m["_original_quantity"] = orig_qty
        m["_original_price"] = str(orig_price)
        m["_invoice_normalized"] = r["_invoice_normalized"]
        faulted_rows.append(m)

    kpis_after = compute_valid_sale_kpis(faulted_rows)
    gz_art = write_jsonl_gz_artifact(
        path=context.workspace_dir / "f09_compensating_qty10_price01.jsonl.gz",
        rows=faulted_rows,
        artifact_role="compensating_qty_price_slice",
    )

    gross_before = Decimal(kpis_before["gross_merchandise_sales"])
    gross_after = Decimal(kpis_after["gross_merchandise_sales"])
    qty_before = kpis_before["gross_quantity_sold"]
    qty_after = kpis_after["gross_quantity_sold"]

    oracle_passed = (
        len(oct12_valid) == 1995
        and gross_before == Decimal("30762.880")
        and gross_after == gross_before
        and qty_after == qty_before * 10
        and kpis_after["average_invoice_value"] == kpis_before["average_invoice_value"]
        and Decimal(kpis_after["average_selling_price"]) == Decimal("0.174888")
        and three_dec_after > three_dec_before
    )

    return InjectorOutput(
        selected_record_count=len(oct12_valid),
        selected_record_identifiers=[row_identifier(r) for r in oct12_valid],
        injection_parameters={"quantity_multiplier": 10, "price_divisor": 10, "event_date": "2011-10-12"},
        injection_operations=[
            {"operation": "multiply_quantity_by_10_and_divide_price_by_10", "rows_affected": len(oct12_valid)}
        ],
        output_artifacts=[gz_art],
        pre_injection_metrics={**kpis_before, "slice_three_decimal_price_count": three_dec_before},
        post_injection_metrics={**kpis_after, "slice_three_decimal_price_count": three_dec_after},
        expected_outcome={"gross_merchandise_sales": "30762.880", "gross_quantity_sold": 175900},
        validation_results={
            "oracle_passed": oracle_passed,
            "checks": {
                "selected_1995_rows": len(oct12_valid) == 1995,
                "exact_revenue_invariance_30762_880": gross_after == Decimal("30762.880") and gross_after == gross_before,
                "quantity_10x_175900": qty_after == 175900,
                "asp_dropped_to_0_174888": Decimal(kpis_after["average_selling_price"]) == Decimal("0.174888"),
                "three_decimal_prices_increased": three_dec_after > three_dec_before,
            },
        },
    )


def run_f12_event_date_shift(
    scenario: ScenarioDefinition,
    context: IsolationContext,
    bundle: BaselineBundle,
) -> InjectorOutput:
    """F12: Shift staging event_date +1 day on 2011-10-12 (2,179 rows) while preserving raw InvoiceDate."""
    oct12_canon = [r for r in bundle.canonical_rows if r.get("_event_date") == "2011-10-12"]
    oct13_canon_valid = [
        r for r in bundle.canonical_rows
        if r.get("_event_date") == "2011-10-13" and r.get("_record_class") == "VALID_SALE"
    ]
    oct12_valid = [r for r in oct12_canon if r.get("_record_class") == "VALID_SALE"]

    oct12_kpis_before = compute_valid_sale_kpis(oct12_valid)
    oct13_kpis_before = compute_valid_sale_kpis(oct13_canon_valid)

    shifted_rows: list[dict[str, Any]] = []
    for r in oct12_canon:
        dt = datetime.fromisoformat(str(r["InvoiceDate"]))
        shifted_event_date = (dt + timedelta(days=1)).date().isoformat()
        m = strip_enrichment(r)
        # Preserve raw InvoiceDate verbatim; shift staging event_date only
        m["_original_event_date"] = r["_event_date"]
        m["_shifted_event_date"] = shifted_event_date
        shifted_rows.append(m)

    oct13_kpis_after = compute_valid_sale_kpis(oct13_canon_valid + oct12_valid)
    gz_art = write_jsonl_gz_artifact(
        path=context.workspace_dir / "f12_shifted_event_dates.jsonl.gz",
        rows=shifted_rows,
        artifact_role="event_date_shifted_slice",
    )

    oracle_passed = (
        len(oct12_canon) == 2179
        and all(r["_shifted_event_date"] == "2011-10-13" for r in shifted_rows)
        and all(r["InvoiceDate"].startswith("2011-10-12") for r in shifted_rows)
        and Decimal(oct13_kpis_after["gross_merchandise_sales"])
        == Decimal(oct13_kpis_before["gross_merchandise_sales"]) + Decimal(oct12_kpis_before["gross_merchandise_sales"])
    )

    return InjectorOutput(
        selected_record_count=len(oct12_canon),
        selected_record_identifiers=[row_identifier(r) for r in oct12_canon],
        injection_parameters={"source_event_date": "2011-10-12", "shift_days": 1, "target_event_date": "2011-10-13"},
        injection_operations=[
            {"operation": "shift_staging_event_date_plus_1_day", "rows_affected": len(oct12_canon)}
        ],
        output_artifacts=[gz_art],
        pre_injection_metrics={
            "oct12_staged_rows": len(oct12_canon),
            "oct12_kpis": oct12_kpis_before,
            "oct13_kpis": oct13_kpis_before,
            "event_date_vs_raw_mismatch_count": 0,
        },
        post_injection_metrics={
            "oct12_staged_rows": 0,
            "oct12_day_activity_status": "MISSING_BATCH",
            "oct13_kpis": oct13_kpis_after,
            "event_date_vs_raw_mismatch_count": len(shifted_rows),
        },
        expected_outcome={"shifted_rows": 2179, "oct12_missing": True, "period_total_conserved": True},
        validation_results={
            "oracle_passed": oracle_passed,
            "checks": {
                "shifted_2179_rows": len(shifted_rows) == 2179,
                "raw_timestamps_unmodified": all(r["InvoiceDate"].startswith("2011-10-12") for r in shifted_rows),
                "oct13_absorbed_oct12_revenue": Decimal(oct13_kpis_after["gross_merchandise_sales"]) == Decimal(oct13_kpis_before["gross_merchandise_sales"]) + Decimal(oct12_kpis_before["gross_merchandise_sales"]),
            },
        },
    )


def run_f13_classification_precedence(
    scenario: ScenarioDefinition,
    context: IsolationContext,
    bundle: BaselineBundle,
) -> InjectorOutput:
    """F13: Invert Step 4/Step 6 precedence moving 3,393 INVENTORY_ADJUSTMENT rows to ZERO_PRICE_LINE."""
    pre_counts = Counter(r["_record_class"] for r in bundle.canonical_rows)
    affected_rows: list[dict[str, Any]] = []
    post_counts: Counter[str] = Counter()

    for r in bundle.canonical_rows:
        new_class, _, _ = classify_record(r, bundle.policy, invert_writeoff_precedence=True)
        post_counts[new_class] += 1
        if new_class != r["_record_class"]:
            m = strip_enrichment(r)
            m["_original_record_class"] = r["_record_class"]
            m["_faulted_record_class"] = new_class
            affected_rows.append(m)

    gz_art = write_jsonl_gz_artifact(
        path=context.workspace_dir / "f13_reclassified_writeoffs.jsonl.gz",
        rows=affected_rows,
        artifact_role="precedence_regression_affected_rows",
    )

    oracle_passed = (
        pre_counts["INVENTORY_ADJUSTMENT"] == 3393
        and post_counts["INVENTORY_ADJUSTMENT"] == 0
        and pre_counts["ZERO_PRICE_LINE"] == 2563
        and post_counts["ZERO_PRICE_LINE"] == 5956
        and pre_counts["VALID_SALE"] == post_counts["VALID_SALE"] == 1_003_134
        and len(affected_rows) == 3393
    )

    post_metrics = {cls: post_counts.get(cls, 0) for cls in pre_counts}
    return InjectorOutput(
        selected_record_count=len(affected_rows),
        selected_record_identifiers=[row_identifier(r) for r in affected_rows],
        injection_parameters={"precedence_bug": "ZERO_PRICE_LINE_before_INVENTORY_ADJUSTMENT"},
        injection_operations=[
            {"operation": "invert_step4_step6_classification_precedence", "rows_reclassified": len(affected_rows)}
        ],
        output_artifacts=[gz_art],
        pre_injection_metrics=dict(pre_counts),
        post_injection_metrics=post_metrics,
        expected_outcome={"INVENTORY_ADJUSTMENT": "3393->0", "ZERO_PRICE_LINE": "2563->5956"},
        validation_results={
            "oracle_passed": oracle_passed,
            "checks": {
                "inventory_adjustment_3393_to_0": pre_counts["INVENTORY_ADJUSTMENT"] == 3393 and post_counts["INVENTORY_ADJUSTMENT"] == 0,
                "zero_price_line_2563_to_5956": pre_counts["ZERO_PRICE_LINE"] == 2563 and post_counts["ZERO_PRICE_LINE"] == 5956,
                "only_3393_rows_changed": len(affected_rows) == 3393,
                "valid_sale_untouched": post_counts["VALID_SALE"] == 1_003_134,
            },
        },
    )


def run_c01_expected_customer_id_missingness(
    scenario: ScenarioDefinition,
    context: IsolationContext,
    bundle: BaselineBundle,
) -> InjectorOutput:
    """C01: Control verifying baseline Customer ID NULL rate (22.77% raw / 22.76% canonical)."""
    raw_nulls = sum(1 for r in bundle.raw_rows if r.get("Customer ID") is None)
    canon_nulls = sum(1 for r in bundle.canonical_rows if r.get("Customer ID") is None)

    inv_null_flags: dict[str, tuple[bool, bool]] = {}
    for r in bundle.canonical_rows:
        inv = r["_invoice_normalized"]
        has_null, has_non_null = inv_null_flags.get(inv, (False, False))
        if r.get("Customer ID") is None:
            has_null = True
        else:
            has_non_null = True
        inv_null_flags[inv] = (has_null, has_non_null)
    mixed_null_invoices = sum(1 for n, nn in inv_null_flags.values() if n and nn)

    report = {
        "raw_total": len(bundle.raw_rows),
        "raw_customer_id_null_count": raw_nulls,
        "canonical_total": len(bundle.canonical_rows),
        "canonical_customer_id_null_count": canon_nulls,
        "mixed_null_customer_invoice_count": mixed_null_invoices,
    }
    art = write_json_artifact(
        path=context.workspace_dir / "c01_customer_id_missingness_control.json",
        payload=report,
        artifact_role="control_verification_report",
        record_count=raw_nulls,
    )
    oracle_passed = (
        raw_nulls == 243007
        and canon_nulls == 235151
        and mixed_null_invoices == 0
    )
    return InjectorOutput(
        selected_record_count=raw_nulls,
        selected_record_identifiers=[],
        injection_parameters={"control_operation": "no_op_baseline_verification"},
        injection_operations=[{"operation": "verify_baseline_customer_id_missingness", "mutations": 0}],
        output_artifacts=[art],
        pre_injection_metrics=report,
        post_injection_metrics=report,
        expected_outcome={"incident_expected": False, "raw_customer_id_null_count": 243007},
        validation_results={
            "oracle_passed": oracle_passed,
            "checks": {
                "raw_nulls_243007": raw_nulls == 243007,
                "canonical_nulls_235151": canon_nulls == 235151,
                "mixed_null_invoices_0": mixed_null_invoices == 0,
            },
        },
    )


def run_c02_legitimate_negative_quantities(
    scenario: ScenarioDefinition,
    context: IsolationContext,
    bundle: BaselineBundle,
) -> InjectorOutput:
    """C02: Control verifying legitimate CANCELLATION_RETURN & INVENTORY_ADJUSTMENT counts."""
    neg_canon = [r for r in bundle.canonical_rows if isinstance(r.get("Quantity"), int) and r["Quantity"] < 0]
    cancel_count = sum(1 for r in neg_canon if r["_record_class"] == "CANCELLATION_RETURN")
    inv_adj_count = sum(1 for r in neg_canon if r["_record_class"] == "INVENTORY_ADJUSTMENT")
    non_c_priced_neg = sum(
        1
        for r in neg_canon
        if not str(r["_invoice_normalized"]).startswith("C")
        and to_decimal(r["Price"]) > Decimal("0")
        and r["_record_class"] == "INVENTORY_ADJUSTMENT"
    )
    zero_qty = sum(1 for r in bundle.canonical_rows if r.get("Quantity") == 0)

    report = {
        "canonical_negative_quantity_total": len(neg_canon),
        "cancellation_return_count": cancel_count,
        "inventory_adjustment_count": inv_adj_count,
        "non_c_priced_inventory_adjustment_count": non_c_priced_neg,
        "zero_quantity_count": zero_qty,
    }
    art = write_json_artifact(
        path=context.workspace_dir / "c02_negative_quantities_control.json",
        payload=report,
        artifact_role="control_verification_report",
        record_count=len(neg_canon),
    )
    oracle_passed = (
        len(neg_canon) == 22496
        and cancel_count == 17913
        and inv_adj_count == 3393
        and non_c_priced_neg == 0
        and zero_qty == 0
    )
    return InjectorOutput(
        selected_record_count=len(neg_canon),
        selected_record_identifiers=[],
        injection_parameters={"control_operation": "no_op_baseline_verification"},
        injection_operations=[{"operation": "verify_legitimate_negative_quantities", "mutations": 0}],
        output_artifacts=[art],
        pre_injection_metrics=report,
        post_injection_metrics=report,
        expected_outcome={"incident_expected": False, "inventory_adjustment_count": 3393},
        validation_results={
            "oracle_passed": oracle_passed,
            "checks": {
                "canonical_neg_22496": len(neg_canon) == 22496,
                "cancellation_returns_17913": cancel_count == 17913,
                "inventory_adjustments_3393": inv_adj_count == 3393,
                "non_c_priced_0": non_c_priced_neg == 0,
            },
        },
    )


def run_c03_legitimate_repeated_pairs(
    scenario: ScenarioDefinition,
    context: IsolationContext,
    bundle: BaselineBundle,
) -> InjectorOutput:
    """C03: Control verifying original (invoice, stock_code) & normalized diagnostic repeated pairs."""
    orig_pairs: dict[tuple[Any, Any], list[dict[str, Any]]] = {}
    norm_pairs: dict[tuple[Any, Any], int] = {}
    seen_exact: set[tuple[Any, ...]] = set()
    exact_dups_remaining = 0

    for r in bundle.canonical_rows:
        k_exact = exact_dedup_key(r)
        if k_exact in seen_exact:
            exact_dups_remaining += 1
        seen_exact.add(k_exact)

        ok = (r.get("Invoice"), r.get("StockCode"))
        orig_pairs.setdefault(ok, []).append(r)

        nk = (r.get("_invoice_normalized"), r.get("_stock_code_normalized"))
        norm_pairs[nk] = norm_pairs.get(nk, 0) + 1

    orig_repeated = {k: v for k, v in orig_pairs.items() if len(v) > 1}
    orig_extra = sum(len(v) - 1 for v in orig_repeated.values())
    orig_total_lines = sum(len(v) for v in orig_repeated.values())

    norm_repeated_cnt = sum(1 for c in norm_pairs.values() if c > 1)
    norm_extra = sum(c - 1 for c in norm_pairs.values() if c > 1)

    report = {
        "canonical_exact_duplicates_remaining": exact_dups_remaining,
        "primary_original_repeated_pairs": len(orig_repeated),
        "primary_original_extra_lines": orig_extra,
        "primary_original_participating_lines": orig_total_lines,
        "diagnostic_normalized_repeated_pairs": norm_repeated_cnt,
        "diagnostic_normalized_extra_lines": norm_extra,
    }
    art = write_json_artifact(
        path=context.workspace_dir / "c03_repeated_pairs_control.json",
        payload=report,
        artifact_role="control_verification_report",
        record_count=orig_total_lines,
    )
    oracle_passed = (
        exact_dups_remaining == 0
        and len(orig_repeated) == 11162
        and orig_extra == 11612
        and orig_total_lines == 22774
        and norm_repeated_cnt == 11165
        and norm_extra == 11615
    )
    return InjectorOutput(
        selected_record_count=orig_total_lines,
        selected_record_identifiers=[],
        injection_parameters={"control_operation": "no_op_baseline_verification"},
        injection_operations=[{"operation": "verify_legitimate_repeated_pairs", "mutations": 0}],
        output_artifacts=[art],
        pre_injection_metrics=report,
        post_injection_metrics=report,
        expected_outcome={"incident_expected": False, "primary_repeated_pairs": 11162},
        validation_results={
            "oracle_passed": oracle_passed,
            "checks": {
                "exact_dups_remaining_0": exact_dups_remaining == 0,
                "primary_pairs_11162_extra_11612": len(orig_repeated) == 11162 and orig_extra == 11612,
                "diagnostic_norm_11165_extra_11615": norm_repeated_cnt == 11165 and norm_extra == 11615,
            },
        },
    )

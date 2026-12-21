"""Deterministic 9-group DQ metric calculator (zero ground-truth leakage).

Reads only observed physical artifacts and (for scope-comparable baseline
comparisons) the immutable clean Phase 3 baseline. Never reads scenario_id,
expected_root_cause, expected_diagnosis, expected_evidence, or expected_metrics.
"""

from __future__ import annotations

import gzip
import json
from collections import Counter
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from analytics.dq_engine.baseline import compute_clean_baseline_snapshot
from analytics.dq_engine.models import (
    DQEngineError,
    DQStatus,
    EvaluationInput,
    MetricObservation,
)
from analytics.fault_injection.baseline import (
    classify_record,
    exact_dedup_key,
    load_classification_policy,
    to_decimal,
)
from analytics.fault_injection.isolation import sha256_file


def _read_json(path_str: str) -> dict[str, Any]:
    p = Path(path_str)
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        raise DQEngineError(f"Malformed JSON artifact '{p}': {exc}") from exc
    if not isinstance(data, dict):
        raise DQEngineError(f"Expected JSON object in '{p}'.")
    return data


def _read_jsonl_gz(path_str: str) -> list[dict[str, Any]]:
    p = Path(path_str)
    rows: list[dict[str, Any]] = []
    try:
        with gzip.open(p, "rt", encoding="utf-8") as fh:
            for line in fh:
                s = line.strip()
                if s:
                    rows.append(json.loads(s))
    except (OSError, json.JSONDecodeError) as exc:
        raise DQEngineError(f"Malformed JSONL.GZ artifact '{p}': {exc}") from exc
    return rows


def _is_valid_numeric(val: Any) -> bool:
    if val is None or isinstance(val, bool):
        return False
    try:
        Decimal(str(val))
        return True
    except (InvalidOperation, ValueError):
        return False


def _is_valid_int(val: Any) -> bool:
    if isinstance(val, bool) or val is None:
        return False
    if isinstance(val, int):
        return True
    if isinstance(val, str):
        s = val.strip()
        if s.startswith(("+", "-")):
            return s[1:].isdigit()
        return s.isdigit()
    return False


def calculate_metrics(
    eval_input: EvaluationInput,
) -> tuple[list[MetricObservation], dict[str, Any], dict[str, list[dict[str, Any]]]]:
    """Calculate metrics for Groups 1–9 from observed data only."""
    if eval_input.input_kind == "baseline":
        return _calculate_baseline_metrics(eval_input)
    return _calculate_artifact_metrics(eval_input)


def _calculate_baseline_metrics(
    eval_input: EvaluationInput,
) -> tuple[list[MetricObservation], dict[str, Any], dict[str, list[dict[str, Any]]]]:
    assert eval_input.baseline_reference_dir is not None
    _, _, bm = compute_clean_baseline_snapshot(eval_input.baseline_reference_dir)
    rec = bm["reconciliation"]
    raw_total = bm["raw_total"]
    obs: list[MetricObservation] = []

    def add(
        gid: str,
        name: str,
        value: Any,
        expected: Any,
        unit: str,
        scope: str,
        status: DQStatus,
    ) -> None:
        obs.append(
            MetricObservation(
                metric_id=f"{gid}.{scope}.{name}",
                metric_group=gid,
                metric_name=name,
                observed_value=value,
                expected_value=expected,
                unit=unit,
                scope=scope,
                status=status,
            )
        )

    for col in ("Invoice", "StockCode", "Quantity", "InvoiceDate", "Price", "Country"):
        add("GROUP_1_COLUMN_NULL_RATES", f"raw_{col.lower().replace(' ', '_')}_null_count", bm["raw_nulls"][col], 0, "rows", "RAW", DQStatus.PASS if bm["raw_nulls"][col] == 0 else DQStatus.FAIL)
    add("GROUP_1_COLUMN_NULL_RATES", "raw_description_null_count", bm["raw_nulls"]["Description"], 4382, "rows", "RAW", DQStatus.INFORMATIONAL)
    add("GROUP_1_COLUMN_NULL_RATES", "raw_customer_id_null_count", bm["raw_nulls"]["Customer ID"], 243007, "rows", "RAW", DQStatus.INFORMATIONAL)
    add("GROUP_1_COLUMN_NULL_RATES", "raw_customer_id_null_pct", str((Decimal(bm["raw_nulls"]["Customer ID"]) * Decimal("100") / Decimal(raw_total)).quantize(Decimal("0.01"))), "22.77", "percent", "RAW", DQStatus.INFORMATIONAL)
    add("GROUP_1_COLUMN_NULL_RATES", "raw_blank_string_count", sum(bm["raw_blanks"].values()), 0, "rows", "RAW", DQStatus.PASS if sum(bm["raw_blanks"].values()) == 0 else DQStatus.FAIL)
    add("GROUP_1_COLUMN_NULL_RATES", "raw_whitespace_only_count", sum(bm["raw_ws"].values()), 0, "rows", "RAW", DQStatus.PASS if sum(bm["raw_ws"].values()) == 0 else DQStatus.FAIL)
    add("GROUP_1_COLUMN_NULL_RATES", "canonical_description_null_count", bm["canon_nulls"]["Description"], 4275, "rows", "CANONICAL_STAGING", DQStatus.INFORMATIONAL)
    add("GROUP_1_COLUMN_NULL_RATES", "canonical_customer_id_null_count", bm["canon_nulls"]["Customer ID"], 235151, "rows", "CANONICAL_STAGING", DQStatus.INFORMATIONAL)

    add("GROUP_2_EXACT_AND_OVERLAP_DUPLICATES", "cross_sheet_overlap_superseded_count", rec["superseded_overlap"], 22523, "rows", "SOURCE_AUDIT", DQStatus.PASS if rec["superseded_overlap"] == 22523 else DQStatus.FAIL)
    add("GROUP_2_EXACT_AND_OVERLAP_DUPLICATES", "within_sheet_duplicates_sheet1", bm["within_sheet_dups"].get("Year 2009-2010", 0), 6865, "rows", "RAW", DQStatus.INFORMATIONAL)
    add("GROUP_2_EXACT_AND_OVERLAP_DUPLICATES", "within_sheet_duplicates_sheet2", bm["within_sheet_dups"].get("Year 2010-2011", 0), 5268, "rows", "RAW", DQStatus.INFORMATIONAL)
    add("GROUP_2_EXACT_AND_OVERLAP_DUPLICATES", "exact_duplicates_removed_after_authority", rec["exact_duplicates_removed"], 11812, "rows", "SOURCE_AUDIT", DQStatus.PASS if rec["exact_duplicates_removed"] == 11812 else DQStatus.FAIL)
    add("GROUP_2_EXACT_AND_OVERLAP_DUPLICATES", "canonical_exact_duplicates_remaining", bm["canon_exact_dups_remaining"], 0, "rows", "CANONICAL_STAGING", DQStatus.PASS if bm["canon_exact_dups_remaining"] == 0 else DQStatus.FAIL)

    rp = bm["repeated_pairs"]
    add("GROUP_3_REPEATED_INVOICE_STOCKCODE", "primary_original_repeated_pairs", rp["primary_original_pairs"], 11162, "pairs", "CANONICAL_STAGING", DQStatus.INFORMATIONAL)
    add("GROUP_3_REPEATED_INVOICE_STOCKCODE", "primary_original_extra_lines", rp["primary_original_extra_lines"], 11612, "rows", "CANONICAL_STAGING", DQStatus.INFORMATIONAL)
    add("GROUP_3_REPEATED_INVOICE_STOCKCODE", "primary_original_total_lines", rp["primary_original_total_lines"], 22774, "rows", "CANONICAL_STAGING", DQStatus.INFORMATIONAL)
    add("GROUP_3_REPEATED_INVOICE_STOCKCODE", "primary_original_diff_qty_pairs", rp["primary_original_diff_qty_pairs"], 10967, "pairs", "CANONICAL_STAGING", DQStatus.INFORMATIONAL)
    add("GROUP_3_REPEATED_INVOICE_STOCKCODE", "primary_original_diff_price_pairs", rp["primary_original_diff_price_pairs"], 929, "pairs", "CANONICAL_STAGING", DQStatus.INFORMATIONAL)
    add("GROUP_3_REPEATED_INVOICE_STOCKCODE", "diagnostic_normalized_repeated_pairs", rp["diagnostic_normalized_pairs"], 11165, "pairs", "CANONICAL_STAGING", DQStatus.INFORMATIONAL)
    add("GROUP_3_REPEATED_INVOICE_STOCKCODE", "diagnostic_normalized_extra_lines", rp["diagnostic_normalized_extra_lines"], 11615, "rows", "CANONICAL_STAGING", DQStatus.INFORMATIONAL)

    qm = bm["quantity"]
    add("GROUP_4_INVALID_QUANTITY", "raw_quantity_zero_count", qm["raw_zero"], 0, "rows", "RAW", DQStatus.PASS if qm["raw_zero"] == 0 else DQStatus.FAIL)
    add("GROUP_4_INVALID_QUANTITY", "raw_quantity_non_integral_count", qm["raw_non_integral"], 0, "rows", "RAW", DQStatus.PASS if qm["raw_non_integral"] == 0 else DQStatus.FAIL)
    add("GROUP_4_INVALID_QUANTITY", "raw_quantity_negative_count", qm["raw_negative"], 22950, "rows", "RAW", DQStatus.INFORMATIONAL)
    add("GROUP_4_INVALID_QUANTITY", "cancellation_return_negative_count", qm["cancellation_return_negative"], 17913, "rows", "CANONICAL_STAGING", DQStatus.INFORMATIONAL)
    add("GROUP_4_INVALID_QUANTITY", "inventory_adjustment_negative_count", qm["inventory_adjustment_negative"], 3393, "rows", "CANONICAL_STAGING", DQStatus.INFORMATIONAL)
    add("GROUP_4_INVALID_QUANTITY", "misclassified_writeoffs_count", qm["misclassified_writeoffs"], 0, "rows", "CANONICAL_STAGING", DQStatus.PASS if qm["misclassified_writeoffs"] == 0 else DQStatus.FAIL)

    pm = bm["price"]
    add("GROUP_5_INVALID_PRICE", "raw_price_parse_error_count", pm["raw_parse_errors"], 0, "rows", "RAW", DQStatus.PASS if pm["raw_parse_errors"] == 0 else DQStatus.FAIL)
    add("GROUP_5_INVALID_PRICE", "raw_price_zero_count", pm["raw_zero"], 6202, "rows", "RAW", DQStatus.INFORMATIONAL)
    add("GROUP_5_INVALID_PRICE", "raw_price_negative_count", pm["raw_negative"], 5, "rows", "RAW", DQStatus.INFORMATIONAL)
    add("GROUP_5_INVALID_PRICE", "raw_price_three_decimals_count", pm["raw_three_decimals"], 18, "rows", "RAW", DQStatus.INFORMATIONAL)
    add("GROUP_5_INVALID_PRICE", "valid_sale_non_positive_price_count", pm["valid_sale_non_pos"], 0, "rows", "CANONICAL_STAGING", DQStatus.PASS if pm["valid_sale_non_pos"] == 0 else DQStatus.FAIL)
    add("GROUP_5_INVALID_PRICE", "non_a_negative_price_count", pm["non_a_negative"], 0, "rows", "CANONICAL_STAGING", DQStatus.PASS if pm["non_a_negative"] == 0 else DQStatus.FAIL)

    im = bm["identifiers_and_dates"]
    add("GROUP_6_INVALID_DATE_AND_ID_FORMATS", "raw_invalid_invoice_date_count", im["raw_invalid_invoice_dates"], 0, "rows", "RAW", DQStatus.PASS if im["raw_invalid_invoice_dates"] == 0 else DQStatus.FAIL)
    add("GROUP_6_INVALID_DATE_AND_ID_FORMATS", "raw_valid_5digit_customer_id_count", im["raw_valid_5digit_customer_ids"], 824364, "rows", "RAW", DQStatus.INFORMATIONAL)
    add("GROUP_6_INVALID_DATE_AND_ID_FORMATS", "raw_invalid_customer_id_count", im["raw_invalid_customer_ids"], 0, "rows", "RAW", DQStatus.PASS if im["raw_invalid_customer_ids"] == 0 else DQStatus.FAIL)
    add("GROUP_6_INVALID_DATE_AND_ID_FORMATS", "raw_customer_id_float_repr_count", im["raw_customer_id_float_repr"], 0, "rows", "RAW", DQStatus.PASS if im["raw_customer_id_float_repr"] == 0 else DQStatus.FAIL)
    add("GROUP_6_INVALID_DATE_AND_ID_FORMATS", "stockcode_normalization_collisions", im["stockcode_normalization_collisions"], 174, "codes", "RAW", DQStatus.INFORMATIONAL)
    add("GROUP_6_INVALID_DATE_AND_ID_FORMATS", "unknown_stockcode_distinct_count", len(im["unknown_stockcodes"]), 2, "codes", "CANONICAL_STAGING", DQStatus.INFORMATIONAL)
    add("GROUP_6_INVALID_DATE_AND_ID_FORMATS", "unresolved_stockcode_distinct_count", im["unresolved_stockcodes_distinct"], 36, "codes", "CANONICAL_STAGING", DQStatus.INFORMATIONAL)
    add("GROUP_6_INVALID_DATE_AND_ID_FORMATS", "leaked_unknown_unresolved_into_valid_sale", im["leaked_unknown_unresolved"], 0, "rows", "CANONICAL_STAGING", DQStatus.PASS if im["leaked_unknown_unresolved"] == 0 else DQStatus.FAIL)

    sm = bm["schema_and_consistency"]
    headers_ok = sm["observed_headers"] == sm["expected_headers"]
    add("GROUP_7_SCHEMA_AND_INVOICE_CONSISTENCY", "source_header_contract_match", headers_ok, True, "bool", "RAW_SCHEMA", DQStatus.PASS if headers_ok else DQStatus.FAIL)
    add("GROUP_7_SCHEMA_AND_INVOICE_CONSISTENCY", "multi_country_invoice_count", sm["multi_country_invoices"], 0, "invoices", "CANONICAL_STAGING", DQStatus.PASS if sm["multi_country_invoices"] == 0 else DQStatus.FAIL)
    add("GROUP_7_SCHEMA_AND_INVOICE_CONSISTENCY", "multi_customer_invoice_count", sm["multi_customer_invoices"], 0, "invoices", "CANONICAL_STAGING", DQStatus.PASS if sm["multi_customer_invoices"] == 0 else DQStatus.FAIL)
    add("GROUP_7_SCHEMA_AND_INVOICE_CONSISTENCY", "mixed_null_customer_invoice_count", sm["mixed_null_customer_invoices"], 0, "invoices", "CANONICAL_STAGING", DQStatus.PASS if sm["mixed_null_customer_invoices"] == 0 else DQStatus.FAIL)
    add("GROUP_7_SCHEMA_AND_INVOICE_CONSISTENCY", "multi_date_invoice_count", sm["multi_date_invoices"], 0, "invoices", "CANONICAL_STAGING", DQStatus.PASS if sm["multi_date_invoices"] == 0 else DQStatus.FAIL)
    add("GROUP_7_SCHEMA_AND_INVOICE_CONSISTENCY", "mixed_sign_invoice_count", sm["mixed_sign_invoices"], 0, "invoices", "CANONICAL_STAGING", DQStatus.PASS if sm["mixed_sign_invoices"] == 0 else DQStatus.FAIL)
    add("GROUP_7_SCHEMA_AND_INVOICE_CONSISTENCY", "multi_country_customer_count", sm["multi_country_customers"], 13, "customers", "CANONICAL_STAGING", DQStatus.INFORMATIONAL)

    cm = bm["calendar_and_volume"]
    recon_diff = raw_total - (rec["superseded_overlap"] + rec["exact_duplicates_removed"] + bm["canon_total"])
    add("GROUP_8_VOLUME_AND_MISSING_BATCH", "raw_total_row_count", raw_total, 1067371, "rows", "RAW", DQStatus.PASS if raw_total == 1067371 else DQStatus.FAIL)
    add("GROUP_8_VOLUME_AND_MISSING_BATCH", "canonical_staging_row_count", bm["canon_total"], 1033036, "rows", "CANONICAL_STAGING", DQStatus.PASS if bm["canon_total"] == 1033036 else DQStatus.FAIL)
    add("GROUP_8_VOLUME_AND_MISSING_BATCH", "reconciliation_residual", recon_diff, 0, "rows", "SOURCE_AUDIT", DQStatus.PASS if recon_diff == 0 else DQStatus.FAIL)
    add("GROUP_8_VOLUME_AND_MISSING_BATCH", "calendar_total_days", cm["total_calendar_days"], 739, "days", "CALENDAR_SPINE", DQStatus.INFORMATIONAL)
    add("GROUP_8_VOLUME_AND_MISSING_BATCH", "calendar_active_dates", cm["active_dates"], 604, "days", "CALENDAR_SPINE", DQStatus.INFORMATIONAL)
    add("GROUP_8_VOLUME_AND_MISSING_BATCH", "calendar_closed_days", cm["closed_days"], 135, "days", "CALENDAR_SPINE", DQStatus.INFORMATIONAL)
    add("GROUP_8_VOLUME_AND_MISSING_BATCH", "missing_expected_trading_days", cm["missing_expected_trading_days"], 0, "days", "CALENDAR_SPINE", DQStatus.PASS if cm["missing_expected_trading_days"] == 0 else DQStatus.FAIL)
    add("GROUP_8_VOLUME_AND_MISSING_BATCH", "gross_merchandise_sales_total", bm["kpis_all"]["gross_merchandise_sales"], "19641408.820", "GBP", "CANONICAL_STAGING", DQStatus.INFORMATIONAL)

    add("GROUP_9_SIMULATED_FRESHNESS", "simulated_ingestion_delay_hours", None, None, "hours", "DEFERRED", DQStatus.DEFERRED)

    return obs, {"mode": "baseline", "baseline_metrics": bm, "reconciliation_residual": recon_diff}, {}


def _calculate_artifact_metrics(
    eval_input: EvaluationInput,
) -> tuple[list[MetricObservation], dict[str, Any], dict[str, list[dict[str, Any]]]]:
    """Inspect physical artifacts inside a Phase 10 fault run or standalone artifact."""
    roles = eval_input.artifacts_by_role
    obs: list[MetricObservation] = []
    facts: dict[str, Any] = {"mode": "artifact", "roles_present": sorted(roles.keys())}
    ev: dict[str, list[dict[str, Any]]] = {}
    policy = load_classification_policy()

    def add(
        gid: str,
        name: str,
        value: Any,
        expected: Any,
        unit: str,
        scope: str,
        status: DQStatus,
    ) -> None:
        obs.append(
            MetricObservation(
                metric_id=f"{gid}.{scope}.{name}",
                metric_group=gid,
                metric_name=name,
                observed_value=value,
                expected_value=expected,
                unit=unit,
                scope=scope,
                status=status,
            )
        )

    if "simulated_batch_metadata" in roles:
        meta = _read_json(roles["simulated_batch_metadata"]["path"])
        facts["simulated_batch_metadata"] = meta
        avail = meta.get("available_batch_count")
        exp = meta.get("expected_batch_count")
        is_exp_day = bool(meta.get("is_expected_trading_day"))
        missing_batch = is_exp_day and avail is not None and exp is not None and avail < exp
        add("GROUP_8_VOLUME_AND_MISSING_BATCH", "available_vs_expected_batch_count", avail, exp, "batches", "BATCH_METADATA", DQStatus.FAIL if missing_batch else DQStatus.PASS)

    if "precommit_integrity_report" in roles:
        rec = _read_json(roles["precommit_integrity_report"]["path"])
        if "truncated_source_file" in roles:
            trunc_path = Path(roles["truncated_source_file"]["path"])
            actual_sha = sha256_file(trunc_path)
            actual_rows = len(_read_jsonl_gz(str(trunc_path)))
            rec = dict(rec)
            rec["independently_verified_sha256"] = actual_sha
            rec["independently_verified_rows"] = actual_rows
            rec["checksum_match"] = actual_sha == rec.get("declared_output_sha256")
            rec["row_count_match"] = actual_rows == rec.get("declared_expected_rows")
        facts["precommit_integrity"] = rec
        ok = bool(rec.get("checksum_match")) and bool(rec.get("row_count_match"))
        add("GROUP_8_VOLUME_AND_MISSING_BATCH", "file_checksum_match", rec.get("checksum_match"), True, "bool", "INGESTION_FILE", DQStatus.PASS if rec.get("checksum_match") else DQStatus.FAIL)
        add("GROUP_8_VOLUME_AND_MISSING_BATCH", "file_row_count_match", rec.get("independently_verified_rows", rec.get("actual_rows")), rec.get("declared_expected_rows"), "rows", "INGESTION_FILE", DQStatus.PASS if ok else DQStatus.FAIL)

    if "batch_provenance_registry" in roles:
        reg = _read_json(roles["batch_provenance_registry"]["path"])
        facts["batch_provenance_registry"] = reg
        dup_batches = reg.get("distinct_batch_ids_sharing_sha256", 0)
        add("GROUP_2_EXACT_AND_OVERLAP_DUPLICATES", "distinct_batch_ids_sharing_sha256", dup_batches, 1, "batches", "BATCH_REGISTRY", DQStatus.FAIL if dup_batches > 1 else DQStatus.PASS)
        if "faulted_raw_batch_replay" in roles:
            rows = _read_jsonl_gz(roles["faulted_raw_batch_replay"]["path"])
            seen: set[tuple[Any, ...]] = set()
            dup_rows = 0
            for r in rows:
                k = exact_dedup_key(r)
                if k in seen:
                    dup_rows += 1
                else:
                    seen.add(k)
            facts["replay_exact_duplicates"] = dup_rows
            add("GROUP_2_EXACT_AND_OVERLAP_DUPLICATES", "cross_batch_exact_duplicate_rows", dup_rows, 0, "rows", "RAW_REPLAY", DQStatus.FAIL if dup_rows > 0 else DQStatus.PASS)

    if "schema_contract_diff" in roles:
        diff = _read_json(roles["schema_contract_diff"]["path"])
        facts["schema_contract_diff"] = diff
        missing = diff.get("missing_expected_headers", [])
        unexpected = diff.get("unexpected_headers", [])
        ok = len(missing) == 0 and len(unexpected) == 0 and bool(diff.get("header_validation_passed"))
        add("GROUP_7_SCHEMA_AND_INVOICE_CONSISTENCY", "missing_expected_headers_count", len(missing), 0, "columns", "RAW_SCHEMA", DQStatus.PASS if ok else DQStatus.FAIL)
        add("GROUP_7_SCHEMA_AND_INVOICE_CONSISTENCY", "unexpected_headers_count", len(unexpected), 0, "columns", "RAW_SCHEMA", DQStatus.PASS if len(unexpected) == 0 else DQStatus.FAIL)

    if "type_drifted_quarantine_fixture" in roles:
        rows = _read_jsonl_gz(roles["type_drifted_quarantine_fixture"]["path"])
        price_errs: list[dict[str, Any]] = []
        qty_errs: list[dict[str, Any]] = []
        for r in rows:
            if not _is_valid_numeric(r.get("Price")):
                price_errs.append({"source_row_number": r.get("_source_row_number"), "field": "Price", "value": r.get("Price")})
            if not _is_valid_int(r.get("Quantity")):
                qty_errs.append({"source_row_number": r.get("_source_row_number"), "field": "Quantity", "value": r.get("Quantity")})
        facts["type_drift"] = {"price_parse_errors": len(price_errs), "quantity_non_integral": len(qty_errs)}
        ev["price_parse_errors"] = price_errs
        ev["quantity_non_integral"] = qty_errs
        add("GROUP_5_INVALID_PRICE", "raw_price_parse_error_count", len(price_errs), 0, "rows", "QUARANTINE", DQStatus.FAIL if price_errs else DQStatus.PASS)
        add("GROUP_4_INVALID_QUANTITY", "raw_quantity_non_integral_count", len(qty_errs), 0, "rows", "QUARANTINE", DQStatus.FAIL if qty_errs else DQStatus.PASS)

    if "mutated_customer_id_slice" in roles:
        rows = _read_jsonl_gz(roles["mutated_customer_id_slice"]["path"])
        null_count = sum(1 for r in rows if r.get("Customer ID") is None)
        facts["mutated_customer_id_nulls"] = {"row_count": len(rows), "null_count": null_count}
        ev["customer_id_null_regression"] = [
            {"source_sheet": r.get("_source_sheet"), "source_row_number": r.get("_source_row_number"), "invoice": r.get("Invoice")}
            for r in rows if r.get("Customer ID") is None
        ]
        add("GROUP_1_COLUMN_NULL_RATES", "slice_customer_id_null_count", null_count, 0, "rows", "SLICE_DELTA", DQStatus.FAIL if null_count > 0 else DQStatus.PASS)

    if "leaked_unknown_stockcode_rows" in roles:
        rows = _read_jsonl_gz(roles["leaked_unknown_stockcode_rows"]["path"])
        leaked: list[dict[str, Any]] = []
        for r in rows:
            safe_class, sc_status, _ = classify_record(r, policy)
            faulted_class = r.get("_faulted_record_class", safe_class)
            if sc_status in ("UNKNOWN", "UNRESOLVED") and faulted_class == "VALID_SALE":
                leaked.append({"source_row_number": r.get("_source_row_number"), "stock_code": r.get("StockCode"), "faulted_class": faulted_class})
        facts["leaked_unknown_stockcodes"] = len(leaked)
        ev["leaked_unknown_stockcodes"] = leaked
        add("GROUP_6_INVALID_DATE_AND_ID_FORMATS", "leaked_unknown_unresolved_into_valid_sale", len(leaked), 0, "rows", "STAGING_SLICE", DQStatus.FAIL if leaked else DQStatus.PASS)

    if "price_scaled_100x_slice" in roles:
        rows = _read_jsonl_gz(roles["price_scaled_100x_slice"]["path"])
        scaled_rows: list[dict[str, Any]] = []
        for r in rows:
            orig_p = to_decimal(r.get("_original_price"))
            cur_p = to_decimal(r.get("Price"))
            if orig_p is not None and cur_p is not None and orig_p > 0 and cur_p != orig_p:
                scaled_rows.append({"source_row_number": r.get("_source_row_number"), "orig_price": str(orig_p), "observed_price": str(cur_p)})
        facts["price_scale_drift"] = {"row_count": len(rows), "changed_price_count": len(scaled_rows)}
        ev["price_scale_drift"] = scaled_rows
        add("GROUP_5_INVALID_PRICE", "unit_price_mismatch_vs_source_count", len(scaled_rows), 0, "rows", "STAGING_SLICE", DQStatus.FAIL if scaled_rows else DQStatus.PASS)

    if "compensating_qty_price_slice" in roles:
        rows = _read_jsonl_gz(roles["compensating_qty_price_slice"]["path"])
        qty_changed = 0
        price_changed = 0
        orig_rev = Decimal("0")
        obs_rev = Decimal("0")
        samples: list[dict[str, Any]] = []
        for r in rows:
            oq = r.get("_original_quantity")
            cq = r.get("Quantity")
            op = to_decimal(r.get("_original_price"))
            cp = to_decimal(r.get("Price"))
            if oq is not None and cq is not None and oq != cq:
                qty_changed += 1
            if op is not None and cp is not None and op != cp:
                price_changed += 1
            if oq is not None and op is not None:
                orig_rev += (Decimal(int(oq)) * op).quantize(Decimal("0.001"))
            if cq is not None and cp is not None:
                obs_rev += (Decimal(int(cq)) * cp).quantize(Decimal("0.001"))
            if (oq is not None and oq != cq) or (op is not None and op != cp):
                samples.append({"source_row_number": r.get("_source_row_number"), "orig_qty": oq, "obs_qty": cq, "orig_price": str(op), "obs_price": str(cp)})
        facts["compensating_qty_price"] = {
            "row_count": len(rows),
            "qty_changed_count": qty_changed,
            "price_changed_count": price_changed,
            "original_gross_sales": str(orig_rev.quantize(Decimal("0.001"))),
            "observed_gross_sales": str(obs_rev.quantize(Decimal("0.001"))),
            "revenue_invariant": orig_rev == obs_rev,
        }
        ev["compensating_qty_price"] = samples
        add("GROUP_4_INVALID_QUANTITY", "quantity_mismatch_vs_source_count", qty_changed, 0, "rows", "STAGING_SLICE", DQStatus.FAIL if qty_changed > 0 else DQStatus.PASS)
        add("GROUP_5_INVALID_PRICE", "unit_price_mismatch_vs_source_count", price_changed, 0, "rows", "STAGING_SLICE", DQStatus.FAIL if price_changed > 0 else DQStatus.PASS)

    if "join_fanout_intermediate_output" in roles:
        rows = _read_jsonl_gz(roles["join_fanout_intermediate_output"]["path"])
        key_counts = Counter((r.get("_source_sheet"), r.get("_source_row_number")) for r in rows)
        multiplied = sum(1 for c in key_counts.values() if c > 1)
        extra = sum(c - 1 for c in key_counts.values() if c > 1)
        facts["join_fanout"] = {"unique_source_rows": len(key_counts), "output_rows": len(rows), "multiplied_source_rows": multiplied, "extra_rows": extra}
        add("GROUP_3_REPEATED_INVOICE_STOCKCODE", "fanout_multiplied_source_rows", extra, 0, "rows", "INTERMEDIATE_OUTPUT", DQStatus.FAIL if extra > 0 else DQStatus.PASS)
        add("GROUP_8_VOLUME_AND_MISSING_BATCH", "intermediate_to_source_extra_rows", extra, 0, "rows", "INTERMEDIATE_OUTPUT", DQStatus.FAIL if extra > 0 else DQStatus.PASS)

    if "over_filtering_reconciliation" in roles:
        rec = _read_json(roles["over_filtering_reconciliation"]["path"])
        dropped = int(rec.get("dropped_rows", 0))
        facts["over_filtering"] = rec
        add("GROUP_8_VOLUME_AND_MISSING_BATCH", "staging_to_intermediate_dropped_valid_sales", dropped, 0, "rows", "INTERMEDIATE_RECON", DQStatus.FAIL if dropped > 0 else DQStatus.PASS)

    if "event_date_shifted_slice" in roles:
        rows = _read_jsonl_gz(roles["event_date_shifted_slice"]["path"])
        mismatches = [
            {"source_row_number": r.get("_source_row_number"), "raw_invoice_date": str(r.get("InvoiceDate"))[:10], "observed_event_date": r.get("_shifted_event_date")}
            for r in rows
            if r.get("_shifted_event_date") and r.get("_shifted_event_date") != str(r.get("InvoiceDate", ""))[:10]
        ]
        facts["event_date_shift"] = {"row_count": len(rows), "mismatch_count": len(mismatches)}
        ev["event_date_shift"] = mismatches
        add("GROUP_6_INVALID_DATE_AND_ID_FORMATS", "event_date_vs_raw_invoice_date_mismatch_count", len(mismatches), 0, "rows", "STAGING_SLICE", DQStatus.FAIL if mismatches else DQStatus.PASS)

    if "precedence_regression_affected_rows" in roles:
        rows = _read_jsonl_gz(roles["precedence_regression_affected_rows"]["path"])
        misclassified = [
            {"source_row_number": r.get("_source_row_number"), "original_class": r.get("_original_record_class"), "faulted_class": r.get("_faulted_record_class")}
            for r in rows
            if r.get("_original_record_class") == "INVENTORY_ADJUSTMENT" and r.get("_faulted_record_class") == "ZERO_PRICE_LINE"
        ]
        facts["precedence_regression"] = {"affected_count": len(misclassified)}
        ev["precedence_regression"] = misclassified
        add("GROUP_4_INVALID_QUANTITY", "misclassified_writeoffs_count", len(misclassified), 0, "rows", "STAGING_SLICE", DQStatus.FAIL if misclassified else DQStatus.PASS)

    if "simulated_replay_freshness_metadata" in roles:
        meta = _read_json(roles["simulated_replay_freshness_metadata"]["path"])
        exp_arr = datetime.fromisoformat(meta["expected_arrival_utc"])
        sim_ing = datetime.fromisoformat(meta["simulated_ingested_at_utc"])
        sla = to_decimal(meta["sla_threshold_hours"]) or Decimal("0")
        calc_delay = (Decimal(str((sim_ing - exp_arr).total_seconds())) / Decimal("3600")).quantize(Decimal("0.01"))
        breached = calc_delay > sla
        facts["freshness"] = {
            "expected_arrival_utc": meta["expected_arrival_utc"],
            "simulated_ingested_at_utc": meta["simulated_ingested_at_utc"],
            "max_historical_invoice_date": meta.get("max_historical_invoice_date"),
            "calculated_delay_hours": str(calc_delay),
            "sla_threshold_hours": str(sla),
            "sla_breached": breached,
        }
        add("GROUP_9_SIMULATED_FRESHNESS", "simulated_ingestion_delay_hours", str(calc_delay), f"<={sla}", "hours", "REPLAY_METADATA", DQStatus.FAIL if breached else DQStatus.PASS)
    else:
        add("GROUP_9_SIMULATED_FRESHNESS", "simulated_ingestion_delay_hours", None, None, "hours", "DEFERRED", DQStatus.DEFERRED)

    if "control_verification_report" in roles:
        rep = _read_json(roles["control_verification_report"]["path"])
        facts["control_verification_report"] = rep
        add("GROUP_8_VOLUME_AND_MISSING_BATCH", "control_report_present", True, True, "bool", "CONTROL_REPORT", DQStatus.INFORMATIONAL)

    return obs, facts, ev

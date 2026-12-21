"""Clean-baseline reference metrics built on Phase 10's read-only baseline loader."""

from __future__ import annotations

from collections import Counter
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from analytics.dq_engine.models import DQEngineError
from analytics.fault_injection.baseline import (
    BaselineBundle,
    compute_valid_sale_kpis,
    exact_dedup_key,
    load_baseline_bundle,
    to_decimal,
)
from analytics.fault_injection.isolation import (
    DEFAULT_BASELINE_DIR,
    compute_baseline_fingerprint,
)

EXPECTED_SOURCE_HEADERS: tuple[str, ...] = (
    "Invoice",
    "StockCode",
    "Description",
    "Quantity",
    "InvoiceDate",
    "Price",
    "Customer ID",
    "Country",
)


def compute_clean_baseline_snapshot(
    baseline_dir: Path = DEFAULT_BASELINE_DIR,
) -> tuple[BaselineBundle, dict[str, Any], dict[str, Any]]:
    """Load the immutable Phase 3 baseline and compute full verified baseline metrics."""
    fp = compute_baseline_fingerprint(baseline_dir)
    bundle = load_baseline_bundle(baseline_dir, fp["aggregate_sha256"])
    metrics = compute_bundle_metrics(bundle)
    return bundle, fp, metrics


def compute_bundle_metrics(bundle: BaselineBundle) -> dict[str, Any]:
    """Compute exact 9-group (1–8 active) baseline metrics from a BaselineBundle."""
    raw_rows = bundle.raw_rows
    canon_rows = bundle.canonical_rows
    raw_total = len(raw_rows)
    canon_total = len(canon_rows)

    # Group 1: NULLs & blank strings
    raw_nulls: dict[str, int] = {}
    raw_blanks: dict[str, int] = {}
    raw_ws: dict[str, int] = {}
    for col in ("Invoice", "StockCode", "Description", "Customer ID", "Country", "Quantity", "InvoiceDate", "Price"):
        n_null = 0
        n_blank = 0
        n_ws = 0
        for r in raw_rows:
            v = r.get(col)
            if v is None:
                n_null += 1
            elif isinstance(v, str):
                if v == "":
                    n_blank += 1
                elif v.strip() == "":
                    n_ws += 1
        raw_nulls[col] = n_null
        raw_blanks[col] = n_blank
        raw_ws[col] = n_ws

    canon_nulls = {
        col: sum(1 for r in canon_rows if r.get(col) is None)
        for col in ("Invoice", "StockCode", "Description", "Customer ID", "Country", "Quantity", "InvoiceDate", "Price")
    }

    # Group 2: Within-sheet duplicates & canonical remaining exact duplicates
    sheet_seen: dict[str, set[tuple[Any, ...]]] = {}
    sheet_dups: dict[str, int] = {}
    for r in raw_rows:
        sh = r.get("_source_sheet", "")
        s = sheet_seen.setdefault(sh, set())
        k = exact_dedup_key(r)
        if k in s:
            sheet_dups[sh] = sheet_dups.get(sh, 0) + 1
        else:
            s.add(k)

    canon_seen: set[tuple[Any, ...]] = set()
    canon_exact_dups = 0
    for r in canon_rows:
        k = exact_dedup_key(r)
        if k in canon_seen:
            canon_exact_dups += 1
        else:
            canon_seen.add(k)

    # Group 3: Repeated (Invoice, StockCode) primary original & normalized diagnostic
    orig_pairs: dict[tuple[Any, Any], list[dict[str, Any]]] = {}
    norm_pairs: dict[tuple[Any, Any], int] = {}
    for r in canon_rows:
        ok = (r.get("Invoice"), r.get("StockCode"))
        orig_pairs.setdefault(ok, []).append(r)
        nk = (r.get("_invoice_normalized"), r.get("_stock_code_normalized"))
        norm_pairs[nk] = norm_pairs.get(nk, 0) + 1

    orig_rep = {k: v for k, v in orig_pairs.items() if len(v) > 1}
    orig_extra = sum(len(v) - 1 for v in orig_rep.values())
    orig_total_lines = sum(len(v) for v in orig_rep.values())
    orig_diff_qty = sum(1 for v in orig_rep.values() if len({r.get("Quantity") for r in v}) > 1)
    orig_diff_price = sum(1 for v in orig_rep.values() if len({to_decimal(r.get("Price")) for r in v}) > 1)

    norm_rep_pairs = sum(1 for c in norm_pairs.values() if c > 1)
    norm_extra = sum(c - 1 for c in norm_pairs.values() if c > 1)

    # Group 4: Quantity validity
    raw_qty_zero = 0
    raw_qty_neg = 0
    raw_qty_non_int = 0
    for r in raw_rows:
        q = r.get("Quantity")
        if q is None:
            continue
        if isinstance(q, bool) or not isinstance(q, int):
            raw_qty_non_int += 1
        elif q == 0:
            raw_qty_zero += 1
        elif q < 0:
            raw_qty_neg += 1

    class_counts = Counter(r["_record_class"] for r in canon_rows)
    canon_qty_zero = sum(1 for r in canon_rows if r.get("Quantity") == 0)
    canon_qty_neg = sum(1 for r in canon_rows if isinstance(r.get("Quantity"), int) and r["Quantity"] < 0)
    cancel_return_neg = sum(
        1 for r in canon_rows
        if r["_record_class"] == "CANCELLATION_RETURN" and isinstance(r.get("Quantity"), int) and r["Quantity"] < 0
    )
    inv_adj_neg = sum(
        1 for r in canon_rows
        if r["_record_class"] == "INVENTORY_ADJUSTMENT" and isinstance(r.get("Quantity"), int) and r["Quantity"] < 0
    )
    misclassified_writeoffs = sum(
        1 for r in canon_rows
        if r["_record_class"] == "ZERO_PRICE_LINE"
        and not str(r.get("_invoice_normalized", "")).startswith("C")
        and isinstance(r.get("Quantity"), int)
        and r["Quantity"] < 0
        and to_decimal(r.get("Price")) == Decimal("0")
    )

    # Group 5: Price validity
    raw_price_zero = 0
    raw_price_neg = 0
    raw_price_3dec = 0
    raw_price_parse_err = 0
    for r in raw_rows:
        pv = r.get("Price")
        if pv is None:
            continue
        try:
            pd = to_decimal(pv)
        except Exception:
            raw_price_parse_err += 1
            continue
        if pd is None:
            continue
        if pd == Decimal("0"):
            raw_price_zero += 1
        elif pd < Decimal("0"):
            raw_price_neg += 1
        if (pd * Decimal("100")) != (pd * Decimal("100")).to_integral_value():
            raw_price_3dec += 1

    valid_sale_non_pos_price = sum(
        1 for r in canon_rows
        if r["_record_class"] == "VALID_SALE" and (to_decimal(r.get("Price")) is None or to_decimal(r.get("Price")) <= Decimal("0"))
    )
    non_a_neg_price = sum(
        1 for r in canon_rows
        if to_decimal(r.get("Price")) is not None
        and to_decimal(r.get("Price")) < Decimal("0")
        and not str(r.get("_invoice_normalized", "")).startswith("A")
    )

    # Group 6: Date & identifier validity
    raw_cust_non_null = sum(1 for r in raw_rows if r.get("Customer ID") is not None)
    raw_cust_valid_5 = 0
    raw_cust_float_repr = 0
    for r in raw_rows:
        cid = r.get("Customer ID")
        if cid is None:
            continue
        if isinstance(cid, float) or (isinstance(cid, str) and cid.endswith(".0")):
            raw_cust_float_repr += 1
            continue
        if isinstance(cid, bool):
            continue
        if isinstance(cid, int) or isinstance(cid, str):
            s = str(cid)
            if len(s) == 5 and s.isdigit():
                raw_cust_valid_5 += 1
    raw_cust_invalid = raw_cust_non_null - raw_cust_valid_5
    raw_invalid_inv_date = sum(1 for r in raw_rows if not isinstance(r.get("InvoiceDate"), str) or len(r["InvoiceDate"]) < 10)

    norm_sc_variants: dict[str, set[str]] = {}
    for r in raw_rows:
        sc = r.get("StockCode")
        if sc is not None:
            nsc = str(sc).strip().upper()
            norm_sc_variants.setdefault(nsc, set()).add(str(sc))
    sc_collisions = sum(1 for vs in norm_sc_variants.values() if len(vs) > 1)

    unknown_codes = sorted({r["_stock_code_normalized"] for r in canon_rows if r.get("_stockcode_status") == "UNKNOWN"})
    unresolved_codes = sorted({r["_stock_code_normalized"] for r in canon_rows if r.get("_stockcode_status") == "UNRESOLVED"})
    unresolved_rows = sum(1 for r in canon_rows if r.get("_stockcode_status") == "UNRESOLVED")
    leaked_unknown_unresolved = sum(
        1 for r in canon_rows if r.get("_stockcode_status") in ("UNKNOWN", "UNRESOLVED") and r["_record_class"] == "VALID_SALE"
    )

    # Group 7: Schema & invoice consistency
    inv_country: dict[str, set[Any]] = {}
    inv_cust: dict[str, set[Any]] = {}
    inv_null_cust: dict[str, list[bool]] = {}
    inv_dates: dict[str, set[str]] = {}
    inv_signs: dict[str, set[int]] = {}
    cust_countries: dict[str, set[Any]] = {}

    for r in canon_rows:
        inv = r["_invoice_normalized"]
        inv_country.setdefault(inv, set()).add(r.get("Country"))
        cid = r.get("Customer ID")
        inv_null_cust.setdefault(inv, [False, False])
        if cid is None:
            inv_null_cust[inv][0] = True
        else:
            inv_null_cust[inv][1] = True
            inv_cust.setdefault(inv, set()).add(cid)
            cust_countries.setdefault(cid, set()).add(r.get("Country"))
        inv_dates.setdefault(inv, set()).add(r["_event_date"])
        q = r.get("Quantity")
        if isinstance(q, int) and q != 0:
            inv_signs.setdefault(inv, set()).add(1 if q > 0 else -1)

    multi_country_inv = sum(1 for s in inv_country.values() if len(s) > 1)
    multi_cust_inv = sum(1 for s in inv_cust.values() if len(s) > 1)
    mixed_null_cust_inv = sum(1 for n, nn in inv_null_cust.values() if n and nn)
    multi_date_inv = sum(1 for s in inv_dates.values() if len(s) > 1)
    mixed_sign_inv = sum(1 for s in inv_signs.values() if len(s) > 1)
    multi_country_cust = sum(1 for s in cust_countries.values() if len(s) > 1)

    # Group 8: Calendar & volume reconciliation
    active_dates = {r["_event_date"] for r in canon_rows}
    cur = date(2009, 12, 1)
    end = date(2011, 12, 9)
    closed_days = 0
    missing_trading_days = 0
    while cur <= end:
        ds = cur.isoformat()
        exc = bundle.calendar_exceptions.get(ds)
        is_exp = (exc["is_expected_trading_day"].lower() == "true") if exc else (cur.isoweekday() != 6)
        if not is_exp:
            closed_days += 1
        elif ds not in active_dates:
            missing_trading_days += 1
        cur += timedelta(days=1)

    valid_sales = [r for r in canon_rows if r["_record_class"] == "VALID_SALE"]
    kpis_all = compute_valid_sale_kpis(valid_sales)
    oct12_sales = [r for r in valid_sales if r["_event_date"] == "2011-10-12"]
    kpis_oct12 = compute_valid_sale_kpis(oct12_sales)

    sheet_headers = list(bundle.manifest.get("source", {}).get("headers", []))

    return {
        "reconciliation": dict(bundle.reconciliation_stats),
        "raw_total": raw_total,
        "canon_total": canon_total,
        "raw_nulls": raw_nulls,
        "raw_blanks": raw_blanks,
        "raw_ws": raw_ws,
        "canon_nulls": canon_nulls,
        "within_sheet_dups": sheet_dups,
        "canon_exact_dups_remaining": canon_exact_dups,
        "repeated_pairs": {
            "primary_original_pairs": len(orig_rep),
            "primary_original_extra_lines": orig_extra,
            "primary_original_total_lines": orig_total_lines,
            "primary_original_diff_qty_pairs": orig_diff_qty,
            "primary_original_diff_price_pairs": orig_diff_price,
            "diagnostic_normalized_pairs": norm_rep_pairs,
            "diagnostic_normalized_extra_lines": norm_extra,
        },
        "quantity": {
            "raw_zero": raw_qty_zero,
            "raw_negative": raw_qty_neg,
            "raw_non_integral": raw_qty_non_int,
            "canon_zero": canon_qty_zero,
            "canon_negative": canon_qty_neg,
            "cancellation_return_negative": cancel_return_neg,
            "inventory_adjustment_negative": inv_adj_neg,
            "misclassified_writeoffs": misclassified_writeoffs,
        },
        "price": {
            "raw_zero": raw_price_zero,
            "raw_negative": raw_price_neg,
            "raw_three_decimals": raw_price_3dec,
            "raw_parse_errors": raw_price_parse_err,
            "valid_sale_non_pos": valid_sale_non_pos_price,
            "non_a_negative": non_a_neg_price,
        },
        "identifiers_and_dates": {
            "raw_invalid_invoice_dates": raw_invalid_inv_date,
            "raw_valid_5digit_customer_ids": raw_cust_valid_5,
            "raw_invalid_customer_ids": raw_cust_invalid,
            "raw_customer_id_float_repr": raw_cust_float_repr,
            "stockcode_normalization_collisions": sc_collisions,
            "unknown_stockcodes": unknown_codes,
            "unresolved_stockcodes_distinct": len(unresolved_codes),
            "unresolved_stockcodes_rows": unresolved_rows,
            "leaked_unknown_unresolved": leaked_unknown_unresolved,
        },
        "schema_and_consistency": {
            "expected_headers": list(EXPECTED_SOURCE_HEADERS),
            "observed_headers": sheet_headers,
            "distinct_invoices": len(inv_country),
            "multi_country_invoices": multi_country_inv,
            "multi_customer_invoices": multi_cust_inv,
            "mixed_null_customer_invoices": mixed_null_cust_inv,
            "multi_date_invoices": multi_date_inv,
            "mixed_sign_invoices": mixed_sign_inv,
            "multi_country_customers": multi_country_cust,
            "class_counts": dict(class_counts),
        },
        "calendar_and_volume": {
            "total_calendar_days": 739,
            "active_dates": len(active_dates),
            "closed_days": closed_days,
            "missing_expected_trading_days": missing_trading_days,
            "special_saturday_2009_12_05_present": "2009-12-05" in active_dates,
            "partial_boundary_2011_12_09_present": "2011-12-09" in active_dates,
        },
        "kpis_all": kpis_all,
        "kpis_oct12": kpis_oct12,
        "oct12_staged_rows": sum(1 for r in canon_rows if r["_event_date"] == "2011-10-12"),
    }


def ensure_baseline_dir(baseline_dir: Path) -> Path:
    resolved = baseline_dir.resolve()
    if not resolved.is_dir() or not (resolved / "manifest.json").is_file():
        raise DQEngineError(f"Valid baseline directory with manifest.json not found: {resolved}")
    return resolved

"""Reproducible read-only profiler for UCI Online Retail II workbook.

Reads data/raw/online_retail_II.xlsx once via openpyxl streaming (read_only=True)
to preserve raw Excel cell types (no float coercion of identifiers) and writes
summary JSON, full StockCode CSV catalogue, and matplotlib visualizations.

Does NOT modify, clean, deduplicate, or overwrite the source workbook.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import matplotlib
matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
import openpyxl
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKBOOK_PATH = REPO_ROOT / "data" / "raw" / "online_retail_II.xlsx"
OUTPUT_DIR = Path(__file__).resolve().parent / "outputs"
CHART_DIR = REPO_ROOT / "docs" / "assets" / "profiling"

COLS = [
    "Invoice",
    "StockCode",
    "Description",
    "Quantity",
    "InvoiceDate",
    "Price",
    "Customer ID",
    "Country",
]

# Known non-merchandise codes from Phase 0 decision rules (case-normalized uppercase)
POSTAGE_CODES = {"POST", "DOT", "C2"}
DISCOUNT_CODES = {"D"}
ACCOUNTING_CODES = {"B", "ADJUST", "ADJUST2", "BANK CHARGES", "AMAZONFEE", "CRUK", "M"}
ADMIN_TEST_CODES = {"S"}
PENDING_PREFIXES = ("GIFT_0001_", "DCGS", "TEST")
PENDING_EXACT = {"PADS", "SP1002"}

MERCH_5_DIGIT = re.compile(r"^[0-9]{5}$")
MERCH_5_SUFFIX_1_2 = re.compile(r"^[0-9]{5}[A-Za-z]{1,2}$")
MERCH_5_SUFFIX_ANY = re.compile(r"^[0-9]{5}[A-Za-z]+$")
INV_NUM = re.compile(r"^[0-9]{6}$")
INV_C = re.compile(r"^C[0-9]{6}$")
INV_A = re.compile(r"^A[0-9]{6}$")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fmt_id(val: Any) -> str | None:
    if val is None:
        return None
    if isinstance(val, bool):
        return str(val)
    if isinstance(val, int):
        return str(val)
    if isinstance(val, float):
        if val.is_integer():
            return str(int(val))
        return repr(val)
    return str(val)


def is_blank(val: Any) -> bool:
    if val is None:
        return False
    return isinstance(val, str) and val.strip() == ""


def norm_key_tuple(row: tuple[Any, ...]) -> tuple[Any, ...]:
    """Canonical 8-column exact-match key preserving ID strings, numbers, timestamps."""
    inv, stock, desc, qty, dt, price, cust, country = row
    qty_k = int(qty) if isinstance(qty, (int, float)) and not isinstance(qty, bool) and float(qty).is_integer() else qty
    price_k = round(float(price), 6) if isinstance(price, (int, float)) and not isinstance(price, bool) else price
    dt_k = dt.isoformat() if isinstance(dt, datetime) else str(dt)
    return (
        fmt_id(inv),
        fmt_id(stock),
        desc if not isinstance(desc, str) else desc,
        qty_k,
        dt_k,
        price_k,
        fmt_id(cust),
        country if not isinstance(country, str) else country,
    )


def invoice_prefix_kind(inv_s: str | None) -> str:
    if inv_s is None or inv_s.strip() == "":
        return "NULL_OR_BLANK"
    s = inv_s.strip()
    if INV_NUM.match(s):
        return "NUMERIC_6"
    if INV_C.match(s):
        return "C_6"
    if INV_A.match(s):
        return "A_6"
    if s.upper().startswith("C"):
        return "C_OTHER"
    if s.upper().startswith("A"):
        return "A_OTHER"
    if s.isdigit():
        return "NUMERIC_OTHER_LEN"
    return "OTHER"


def stockcode_pattern(code_norm: str | None) -> str:
    if code_norm is None or code_norm == "":
        return "NULL_OR_BLANK"
    if MERCH_5_DIGIT.match(code_norm):
        return "5_DIGIT"
    if MERCH_5_SUFFIX_1_2.match(code_norm):
        return "5_DIGIT_1_2_ALPHA"
    if MERCH_5_SUFFIX_ANY.match(code_norm):
        return "5_DIGIT_3+_ALPHA"
    if code_norm.isdigit():
        return f"DIGITS_{len(code_norm)}"
    return "NON_STANDARD"


def stockcode_provisional_group(code_norm: str | None) -> str:
    if code_norm is None or code_norm == "":
        return "NULL_OR_BLANK"
    if code_norm in POSTAGE_CODES:
        return "POSTAGE_DELIVERY"
    if code_norm in DISCOUNT_CODES:
        return "DISCOUNT"
    if code_norm in ACCOUNTING_CODES:
        return "ACCOUNTING_ADJ_FEE"
    if code_norm in ADMIN_TEST_CODES or code_norm.startswith("TEST"):
        return "TEST_ADMIN_SAMPLE"
    if code_norm in PENDING_EXACT or code_norm.startswith(PENDING_PREFIXES):
        return "PENDING_CONFIRMATION"
    if MERCH_5_DIGIT.match(code_norm) or MERCH_5_SUFFIX_1_2.match(code_norm):
        return "MERCHANDISE_PROVISIONAL"
    return "UNKNOWN_OR_AMBIGUOUS"


def row_provisional_class(inv_s: str | None, stock_norm: str | None, qty: Any, price: Any, dt: Any) -> str:
    """Apply Phase 0 provisional record classification (read-only analysis)."""
    if (
        inv_s is None
        or inv_s.strip() == ""
        or stock_norm is None
        or stock_norm == ""
        or not isinstance(dt, datetime)
        or not isinstance(qty, (int, float))
        or isinstance(qty, bool)
        or not isinstance(price, (int, float))
        or isinstance(price, bool)
    ):
        return "ANOMALOUS_RECORD"

    inv_t = inv_s.strip()
    is_c = inv_t.upper().startswith("C")
    is_a = inv_t.upper().startswith("A")
    sc_grp = stockcode_provisional_group(stock_norm)

    if qty == 0:
        return "ANOMALOUS_RECORD"
    if is_a or sc_grp == "ACCOUNTING_ADJ_FEE" or price < 0:
        return "ACCOUNTING_ADJUSTMENT"
    if sc_grp == "TEST_ADMIN_SAMPLE":
        return "NON_MERCHANDISE_TEST_SAMPLE"
    if sc_grp in {"POSTAGE_DELIVERY", "DISCOUNT"}:
        return "NON_MERCHANDISE_FEE"
    if sc_grp in {"PENDING_CONFIRMATION", "UNKNOWN_OR_AMBIGUOUS"}:
        return "PENDING_UNKNOWN_STOCKCODE"
    if price == 0:
        return "ZERO_PRICE_LINE"
    if is_c:
        return "CANCELLATION_RETURN" if (qty < 0 and price > 0) else "ANOMALOUS_RECORD"
    if qty < 0:
        return "INVENTORY_ADJUSTMENT"
    if INV_NUM.match(inv_t) and qty > 0 and price > 0:
        return "VALID_SALE"
    return "ANOMALOUS_RECORD"


def numeric_summary(series: pd.Series) -> dict[str, Any]:
    s = series.dropna()
    if len(s) == 0:
        return {"count": 0}
    qs = [0.0, 0.01, 0.05, 0.25, 0.5, 0.75, 0.9, 0.95, 0.99, 0.999, 1.0]
    vals = np.quantile(s.to_numpy(dtype=np.float64), qs)
    keys = ["min", "p01", "p05", "p25", "p50", "p75", "p90", "p95", "p99", "p999", "max"]
    out = {k: round(float(v), 4) for k, v in zip(keys, vals)}
    out["count"] = int(len(s))
    out["mean"] = round(float(s.mean()), 4)
    out["std"] = round(float(s.std()), 4)
    out["sum"] = round(float(s.sum()), 2)
    return out


def profile_sheet_stats(rows_df: pd.DataFrame, type_counts: dict[str, dict[str, int]], blank_counts: dict[str, int], ws_stats: dict[str, int]) -> dict[str, Any]:
    n = len(rows_df)
    missing = {}
    for c in COLS:
        null_c = int(rows_df[c].isna().sum())
        blk_c = int(blank_counts[c])
        missing[c] = {
            "null_count": null_c,
            "blank_string_count": blk_c,
            "total_missing_or_blank": null_c + blk_c,
            "missing_pct": round(100.0 * (null_c + blk_c) / n, 4) if n else None,
        }

    qty_num = pd.to_numeric(rows_df["Quantity"], errors="coerce")
    price_num = pd.to_numeric(rows_df["Price"], errors="coerce")
    dt_vals = rows_df["InvoiceDate"]
    valid_dt = dt_vals[dt_vals.notna()]

    inv_nonnull = rows_df["Invoice"].dropna()
    sc_nonnull = rows_df["StockCode"].dropna()
    sc_norm = sc_nonnull.str.strip().str.upper()

    return {
        "rows": int(n),
        "distinct_invoices_raw": int(inv_nonnull.nunique()),
        "distinct_stockcodes_raw": int(sc_nonnull.nunique()),
        "distinct_stockcodes_upper_trimmed": int(sc_norm.nunique()),
        "distinct_descriptions_raw": int(rows_df["Description"].dropna().nunique()),
        "distinct_customer_ids_nonnull": int(rows_df["Customer ID"].dropna().nunique()),
        "distinct_countries": int(rows_df["Country"].dropna().nunique()),
        "min_invoice_date": valid_dt.min().isoformat() if len(valid_dt) else None,
        "max_invoice_date": valid_dt.max().isoformat() if len(valid_dt) else None,
        "quantity_negative": int((qty_num < 0).sum()),
        "quantity_zero": int((qty_num == 0).sum()),
        "quantity_positive": int((qty_num > 0).sum()),
        "quantity_non_numeric": int(qty_num.isna().sum()),
        "price_negative": int((price_num < 0).sum()),
        "price_zero": int((price_num == 0).sum()),
        "price_positive": int((price_num > 0).sum()),
        "price_non_numeric": int(price_num.isna().sum()),
        "missing": missing,
        "raw_python_types": type_counts,
        "whitespace_trimmed_diffs": ws_stats,
        "invoice_prefix_counts": dict(inv_nonnull.map(invoice_prefix_kind).value_counts().sort_index()),
    }


def main() -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    CHART_DIR.mkdir(parents=True, exist_ok=True)

    file_size = WORKBOOK_PATH.stat().st_size
    file_sha256 = sha256_file(WORKBOOK_PATH)
    print(f"Workbook: {WORKBOOK_PATH} ({file_size:,} bytes, sha256={file_sha256})")

    wb = openpyxl.load_workbook(WORKBOOK_PATH, read_only=True, data_only=True)
    sheet_names = list(wb.sheetnames)
    print(f"Sheets: {sheet_names}")

    sheet_meta: dict[str, Any] = {}
    sheet_dfs: dict[str, pd.DataFrame] = {}
    sheet_type_counts: dict[str, dict[str, dict[str, int]]] = {}
    sheet_blank_counts: dict[str, dict[str, int]] = {}
    sheet_ws_stats: dict[str, dict[str, int]] = {}
    sheet_key_counters: dict[str, Counter[tuple[Any, ...]]] = {}
    sheet_overlap_counters: dict[str, Counter[tuple[Any, ...]]] = {}
    sheet_overlap_non_identical_samples: dict[str, list[Any]] = {}

    overlap_start = datetime(2010, 12, 1, 0, 0, 0)
    overlap_end_excl = datetime(2010, 12, 10, 0, 0, 0)

    non_int_qty = 0
    non_int_cust = 0
    non_datetime_rows: list[Any] = []
    non_numeric_price_rows: list[Any] = []
    nonzero_second_count = 0
    midnight_dt_count = 0
    non_2dp_price_count = 0
    non_2dp_price_examples: Counter[str] = Counter()
    cust_len_counts: Counter[int] = Counter()
    non_digit_cust_examples: list[str] = []
    non_std_invoice_examples: dict[str, list[str]] = defaultdict(list)

    all_records: list[tuple[Any, ...]] = []

    for sname in sheet_names:
        ws = wb[sname]
        rows_iter = ws.iter_rows(values_only=True)
        headers = next(rows_iter)
        headers_repr = [repr(h) for h in headers]
        headers_str = [str(h) for h in headers]
        print(f"Reading sheet '{sname}' (max_row={ws.max_row}, max_col={ws.max_column}, headers={headers_repr})...")

        t_counts: dict[str, Counter[str]] = {c: Counter() for c in COLS}
        b_counts: dict[str, int] = {c: 0 for c in COLS}
        w_stats: dict[str, int] = {c: 0 for c in COLS}
        k_counter: Counter[tuple[Any, ...]] = Counter()
        o_counter: Counter[tuple[Any, ...]] = Counter()

        n_rows = 0
        extra_cols_rows = 0
        min_dt = None
        max_dt = None

        for raw in rows_iter:
            if raw is None or len(raw) == 0 or all(v is None for v in raw):
                continue
            if len(raw) != 8:
                extra_cols_rows += 1
            row = raw[:8]
            n_rows += 1

            for idx, c in enumerate(COLS):
                v = row[idx]
                t_counts[c][type(v).__name__] += 1
                if is_blank(v):
                    b_counts[c] += 1
                if isinstance(v, str) and v != v.strip():
                    w_stats[c] += 1

            inv, stock, desc, qty, dt, price, cust, country = row
            inv_s = fmt_id(inv)
            stock_s = fmt_id(stock)
            cust_s = fmt_id(cust)
            desc_s = None if desc is None else str(desc)
            country_s = None if country is None else str(country)

            # Check unusual representations
            if isinstance(qty, float) and not qty.is_integer():
                non_int_qty += 1
            if isinstance(cust, float) and not cust.is_integer():
                non_int_cust += 1
            if cust_s is not None:
                cs = cust_s.strip()
                if cs.isdigit():
                    cust_len_counts[len(cs)] += 1
                elif len(non_digit_cust_examples) < 20:
                    non_digit_cust_examples.append(repr(cust))

            if isinstance(dt, datetime):
                if min_dt is None or dt < min_dt:
                    min_dt = dt
                if max_dt is None or dt > max_dt:
                    max_dt = dt
                if dt.second != 0 or dt.microsecond != 0:
                    nonzero_second_count += 1
                if dt.hour == 0 and dt.minute == 0 and dt.second == 0:
                    midnight_dt_count += 1
            else:
                if len(non_datetime_rows) < 20:
                    non_datetime_rows.append((sname, n_rows, repr(dt)))

            if isinstance(price, (int, float)) and not isinstance(price, bool):
                rp = round(float(price), 2)
                if abs(float(price) - rp) > 1e-9:
                    non_2dp_price_count += 1
                    non_2dp_price_examples[f"{stock_s}={price}"] += 1
            else:
                if len(non_numeric_price_rows) < 20:
                    non_numeric_price_rows.append((sname, n_rows, repr(price)))

            pk = invoice_prefix_kind(inv_s)
            if pk not in {"NUMERIC_6", "C_6"} and len(non_std_invoice_examples[pk]) < 25:
                ex = repr(inv)
                if ex not in non_std_invoice_examples[pk]:
                    non_std_invoice_examples[pk].append(ex)

            kt = norm_key_tuple(row)
            k_counter[kt] += 1
            if isinstance(dt, datetime) and overlap_start <= dt < overlap_end_excl:
                o_counter[kt] += 1

            all_records.append(
                (
                    sname,
                    inv_s,
                    stock_s,
                    desc_s,
                    int(qty) if isinstance(qty, (int, float)) and not isinstance(qty, bool) and float(qty).is_integer() else qty,
                    dt if isinstance(dt, datetime) else pd.NaT,
                    float(price) if isinstance(price, (int, float)) and not isinstance(price, bool) else np.nan,
                    cust_s,
                    country_s,
                    isinstance(dt, datetime),
                )
            )

        sheet_meta[sname] = {
            "openpyxl_max_row": int(ws.max_row),
            "openpyxl_max_col": int(ws.max_column),
            "headers_exact": headers_str,
            "headers_repr": headers_repr,
            "data_rows": int(n_rows),
            "non_8_col_rows": int(extra_cols_rows),
            "min_date": min_dt.isoformat() if min_dt else None,
            "max_date": max_dt.isoformat() if max_dt else None,
        }
        sheet_type_counts[sname] = {c: dict(tc) for c, tc in t_counts.items()}
        sheet_blank_counts[sname] = b_counts
        sheet_ws_stats[sname] = w_stats
        sheet_key_counters[sname] = k_counter
        sheet_overlap_counters[sname] = o_counter
        print(f"  -> {n_rows:,} data rows, {sum(o_counter.values()):,} rows in 2010-12-01..2010-12-09")

    wb.close()

    # Build master DataFrame (single copy in memory)
    df = pd.DataFrame(
        all_records,
        columns=["source_sheet"] + COLS + ["is_valid_dt"],
    )
    del all_records

    # Ensure string dtype compatibility cleanly
    df["stock_norm"] = df["StockCode"].fillna("").str.strip().str.upper()
    df["inv_norm"] = df["Invoice"].fillna("").str.strip().str.upper()
    df["desc_norm"] = df["Description"].fillna("").str.strip().str.upper()
    df["country_norm"] = df["Country"].fillna("").str.strip()
    df["date"] = df["InvoiceDate"].dt.date

    # Per-sheet stats
    per_sheet_stats: dict[str, Any] = {}
    for sname in sheet_names:
        sub = df[df["source_sheet"] == sname]
        per_sheet_stats[sname] = profile_sheet_stats(
            sub, sheet_type_counts[sname], sheet_blank_counts[sname], sheet_ws_stats[sname]
        )

    # Combined raw stats (includes overlap)
    comb_types = {c: dict(sum((Counter(sheet_type_counts[s][c]) for s in sheet_names), Counter())) for c in COLS}
    comb_blanks = {c: sum(sheet_blank_counts[s][c] for s in sheet_names) for c in COLS}
    comb_ws = {c: sum(sheet_ws_stats[s][c] for s in sheet_names) for c in COLS}
    combined_raw_stats = profile_sheet_stats(df, comb_types, comb_blanks, comb_ws)

    # Overlap & Duplicate analysis
    s1, s2 = sheet_names[0], sheet_names[1]
    c1, c2 = sheet_key_counters[s1], sheet_key_counters[s2]
    o1, o2 = sheet_overlap_counters[s1], sheet_overlap_counters[s2]

    # Check if s1 has rows > 2010-12-09 or s2 has rows < 2010-12-01
    s1_after_dec9 = int(((df["source_sheet"] == s1) & (df["InvoiceDate"] >= overlap_end_excl)).sum())
    s2_before_dec1 = int(((df["source_sheet"] == s2) & (df["InvoiceDate"] < overlap_start)).sum())

    # Exact duplicate counts inside each sheet
    s1_total_rows = int(sum(c1.values()))
    s1_unique_rows = len(c1)
    s1_within_dups = s1_total_rows - s1_unique_rows
    s1_ov_rows = int(sum(o1.values()))
    s1_ov_unique = len(o1)
    s1_ov_within_dups = s1_ov_rows - s1_ov_unique

    s2_total_rows = int(sum(c2.values()))
    s2_unique_rows = len(c2)
    s2_within_dups = s2_total_rows - s2_unique_rows
    s2_ov_rows = int(sum(o2.values()))
    s2_ov_unique = len(o2)
    s2_ov_within_dups = s2_ov_rows - s2_ov_unique

    # Multiset comparison inside Dec 1-9, 2010
    ov_intersection_multiset = o1 & o2
    ov_only_s1 = o1 - o2
    ov_only_s2 = o2 - o1

    # Also check across FULL sheets (any row matching between s1 and s2 anywhere!)
    full_cross_intersection = c1 & c2
    full_comb_counter = c1 + c2
    full_comb_total = int(sum(full_comb_counter.values()))
    full_comb_unique = len(full_comb_counter)
    full_comb_exact_dups = full_comb_total - full_comb_unique

    # Check overlap dates breakdown by date per sheet
    ov_df = df[(df["InvoiceDate"] >= overlap_start) & (df["InvoiceDate"] < overlap_end_excl)]
    ov_by_date = (
        ov_df.groupby(["date", "source_sheet"])
        .size()
        .unstack(fill_value=0)
        .reset_index()
    )
    ov_by_date["date"] = ov_by_date["date"].astype(str)

    # Check if overlap invoice sets match
    ov_inv_s1 = set(ov_df[ov_df["source_sheet"] == s1]["Invoice"].dropna())
    ov_inv_s2 = set(ov_df[ov_df["source_sheet"] == s2]["Invoice"].dropna())

    # Check non-matching overlap rows by sheet & date & sample
    only_s1_samples = [
        {"row": list(k), "extra_count": int(v)} for k, v in list(ov_only_s1.items())[:15]
    ]
    only_s2_samples = [
        {"row": list(k), "extra_count": int(v)} for k, v in list(ov_only_s2.items())[:15]
    ]

    # Build Phase 0 overlap-resolved + exact-dedup view (IN MEMORY ONLY)
    # Step 1: Resolve sheet overlap by taking Year 2010-2011 for >= 2010-12-01 (and check difference vs full dedup!)
    overlap_resolved_mask = ~((df["source_sheet"] == s1) & (df["InvoiceDate"] >= overlap_start))
    df_no_overlap = df[overlap_resolved_mask].copy()
    overlap_removed_by_rule = int(len(df) - len(df_no_overlap))

    # Step 2: Exact 8-column duplicates within overlap-resolved view
    exact_dup_keys = ["Invoice", "StockCode", "Description", "Quantity", "InvoiceDate", "Price", "Customer ID", "Country"]
    is_exact_dup_after_overlap = df_no_overlap.duplicated(subset=exact_dup_keys, keep="first")
    exact_dup_removed_after_overlap = int(is_exact_dup_after_overlap.sum())
    df_dedup = df_no_overlap[~is_exact_dup_after_overlap].copy()

    # Check repeated (Invoice, StockCode) in df_dedup (legitimate vs suspicious)
    pair_counts = df_dedup.groupby(["inv_norm", "stock_norm"], dropna=False).size()
    repeated_pairs = pair_counts[pair_counts > 1]
    repeated_extra_rows = int((repeated_pairs - 1).sum())
    rep_df = df_dedup.merge(
        repeated_pairs.rename("pair_cnt").reset_index(),
        on=["inv_norm", "stock_norm"],
        how="inner",
    )
    rep_diff_qty = 0
    rep_diff_price = 0
    rep_diff_dt = 0
    rep_diff_desc = 0
    rep_all_same_except_dt = 0
    for _, grp in rep_df.groupby(["inv_norm", "stock_norm"], dropna=False):
        q_u = grp["Quantity"].nunique(dropna=False)
        p_u = grp["Price"].nunique(dropna=False)
        t_u = grp["InvoiceDate"].nunique(dropna=False)
        d_u = grp["Description"].nunique(dropna=False)
        if q_u > 1:
            rep_diff_qty += 1
        if p_u > 1:
            rep_diff_price += 1
        if t_u > 1:
            rep_diff_dt += 1
        if d_u > 1:
            rep_diff_desc += 1
        if q_u == 1 and p_u == 1 and d_u == 1 and t_u > 1:
            rep_all_same_except_dt += 1

    # Also compute combined overlap-resolved (NOT exact-deduped) & exact-dedup stats
    combined_no_overlap_stats = {
        "rows": int(len(df_no_overlap)),
        "distinct_invoices_raw": int(df_no_overlap["Invoice"].dropna().nunique()),
        "distinct_stockcodes_raw": int(df_no_overlap["StockCode"].dropna().nunique()),
        "distinct_stockcodes_upper_trimmed": int(df_no_overlap["stock_norm"].replace("", np.nan).dropna().nunique()),
        "distinct_customer_ids_nonnull": int(df_no_overlap["Customer ID"].dropna().nunique()),
        "distinct_countries": int(df_no_overlap["Country"].dropna().nunique()),
        "min_invoice_date": df_no_overlap["InvoiceDate"].min().isoformat(),
        "max_invoice_date": df_no_overlap["InvoiceDate"].max().isoformat(),
        "quantity_negative": int((df_no_overlap["Quantity"] < 0).sum()),
        "quantity_zero": int((df_no_overlap["Quantity"] == 0).sum()),
        "quantity_positive": int((df_no_overlap["Quantity"] > 0).sum()),
        "price_negative": int((df_no_overlap["Price"] < 0).sum()),
        "price_zero": int((df_no_overlap["Price"] == 0).sum()),
        "price_positive": int((df_no_overlap["Price"] > 0).sum()),
        "missing": {c: int(df_no_overlap[c].isna().sum()) for c in COLS},
    }

    combined_dedup_stats = {
        "rows": int(len(df_dedup)),
        "distinct_invoices_raw": int(df_dedup["Invoice"].dropna().nunique()),
        "distinct_stockcodes_raw": int(df_dedup["StockCode"].dropna().nunique()),
        "distinct_stockcodes_upper_trimmed": int(df_dedup["stock_norm"].replace("", np.nan).dropna().nunique()),
        "distinct_customer_ids_nonnull": int(df_dedup["Customer ID"].dropna().nunique()),
        "distinct_countries": int(df_dedup["Country"].dropna().nunique()),
        "min_invoice_date": df_dedup["InvoiceDate"].min().isoformat(),
        "max_invoice_date": df_dedup["InvoiceDate"].max().isoformat(),
        "quantity_negative": int((df_dedup["Quantity"] < 0).sum()),
        "quantity_zero": int((df_dedup["Quantity"] == 0).sum()),
        "quantity_positive": int((df_dedup["Quantity"] > 0).sum()),
        "price_negative": int((df_dedup["Price"] < 0).sum()),
        "price_zero": int((df_dedup["Price"] == 0).sum()),
        "price_positive": int((df_dedup["Price"] > 0).sum()),
        "missing": {c: int(df_dedup[c].isna().sum()) for c in COLS},
    }

    # Note any difference between dropping s1>=2010-12-01+dedup vs simply deduplicating full combined workbook
    diff_dedup_methods = int(len(df_dedup) - full_comb_unique)

    # StockCode case-collision analysis
    raw_sc_to_norm = df[["StockCode", "stock_norm"]].dropna().drop_duplicates()
    case_collisions = (
        raw_sc_to_norm.groupby("stock_norm")["StockCode"]
        .agg(["nunique", lambda s: sorted(s.tolist())])
        .reset_index()
    )
    case_collisions.columns = ["stock_norm", "variant_count", "raw_variants"]
    case_collisions = case_collisions[case_collisions["variant_count"] > 1].sort_values("stock_norm")

    # Invoice consistency checks on df_dedup
    inv_grp = df_dedup.groupby("inv_norm", dropna=False)
    inv_multi_country = int((inv_grp["country_norm"].nunique() > 1).sum())
    inv_multi_cust = int((inv_grp["Customer ID"].nunique(dropna=True) > 1).sum())
    inv_null_and_nonnull_cust = int(((inv_grp["Customer ID"].count() > 0) & (inv_grp["Customer ID"].size() != inv_grp["Customer ID"].count())).sum())
    inv_multi_date = int((inv_grp["date"].nunique() > 1).sum())
    inv_pos_and_neg_qty = int(((inv_grp["Quantity"].min() < 0) & (inv_grp["Quantity"].max() > 0)).sum())
    cust_multi_country = int((df_dedup.dropna(subset=["Customer ID"]).groupby("Customer ID")["country_norm"].nunique() > 1).sum())
    cust_multi_country_examples = (
        df_dedup.dropna(subset=["Customer ID"])
        .groupby("Customer ID")["country_norm"]
        .agg(lambda s: sorted(set(s)))
    )
    cust_multi_country_examples = cust_multi_country_examples[cust_multi_country_examples.map(len) > 1].head(10).to_dict()

    # Classify rows provisionally on df_dedup
    df_dedup["inv_prefix"] = df_dedup["Invoice"].map(invoice_prefix_kind)
    df_dedup["sc_group"] = df_dedup["stock_norm"].map(stockcode_provisional_group)
    df_dedup["record_class"] = [
        row_provisional_class(inv, sn, q, p, dt)
        for inv, sn, q, p, dt in zip(
            df_dedup["Invoice"],
            df_dedup["stock_norm"],
            df_dedup["Quantity"],
            df_dedup["Price"],
            df_dedup["InvoiceDate"],
        )
    ]
    df_dedup["line_revenue"] = df_dedup["Quantity"].astype(np.float64) * df_dedup["Price"].astype(np.float64)

    record_class_counts = {
        k: int(v) for k, v in df_dedup["record_class"].value_counts().items()
    }
    record_class_rev_sum = {
        k: round(float(v), 2) for k, v in df_dedup.groupby("record_class")["line_revenue"].sum().items()
    }

    # Detailed StockCode catalogue (from df_no_overlap? Better: from df_raw so EVERY code is represented, plus dedup_rows!)
    df["sc_pattern"] = df["stock_norm"].map(stockcode_pattern)
    df["sc_group"] = df["stock_norm"].map(stockcode_provisional_group)
    df["line_revenue"] = df["Quantity"].astype(np.float64) * df["Price"].astype(np.float64)

    # Full catalogue on df_dedup + raw row count per stock_norm
    raw_sc_counts = df.groupby("stock_norm").size().to_dict()
    sc_rows = []
    for sn, g in df_dedup.groupby("stock_norm", dropna=False):
        descs = g["Description"].dropna().value_counts()
        top_descs = " | ".join(f"{d} ({cnt})" for d, cnt in descs.head(3).items())
        inv_pref = g["inv_prefix"].value_counts().to_dict()
        raw_vars = sorted(set(df.loc[df["stock_norm"] == sn, "StockCode"].dropna().tolist()))
        sheets = sorted(set(g["source_sheet"].tolist()))
        cust_nn = int(g["Customer ID"].notna().sum())
        sc_rows.append(
            {
                "stock_norm": sn,
                "raw_variants": "|".join(raw_vars),
                "pattern": stockcode_pattern(sn),
                "provisional_group": stockcode_provisional_group(sn),
                "raw_rows": int(raw_sc_counts.get(sn, 0)),
                "dedup_rows": int(len(g)),
                "sheets": "|".join(sheets),
                "distinct_desc_raw": int(g["Description"].dropna().nunique()),
                "distinct_desc_norm": int(g["desc_norm"].replace("", np.nan).dropna().nunique()),
                "missing_desc_rows": int(g["Description"].isna().sum() + (g["Description"].fillna("").str.strip() == "").sum()),
                "qty_neg": int((g["Quantity"] < 0).sum()),
                "qty_zero": int((g["Quantity"] == 0).sum()),
                "qty_pos": int((g["Quantity"] > 0).sum()),
                "qty_min": int(g["Quantity"].min()) if g["Quantity"].notna().any() else None,
                "qty_median": float(g["Quantity"].median()) if g["Quantity"].notna().any() else None,
                "qty_max": int(g["Quantity"].max()) if g["Quantity"].notna().any() else None,
                "price_neg": int((g["Price"] < 0).sum()),
                "price_zero": int((g["Price"] == 0).sum()),
                "price_pos": int((g["Price"] > 0).sum()),
                "price_min": round(float(g["Price"].min()), 4) if g["Price"].notna().any() else None,
                "price_median": round(float(g["Price"].median()), 4) if g["Price"].notna().any() else None,
                "price_max": round(float(g["Price"].max()), 4) if g["Price"].notna().any() else None,
                "cust_nonnull": cust_nn,
                "cust_nonnull_pct": round(100.0 * cust_nn / len(g), 2),
                "inv_numeric": int(inv_pref.get("NUMERIC_6", 0) + inv_pref.get("NUMERIC_OTHER_LEN", 0)),
                "inv_C": int(inv_pref.get("C_6", 0) + inv_pref.get("C_OTHER", 0)),
                "inv_A": int(inv_pref.get("A_6", 0) + inv_pref.get("A_OTHER", 0)),
                "inv_other": int(sum(v for k, v in inv_pref.items() if k not in {"NUMERIC_6", "NUMERIC_OTHER_LEN", "C_6", "C_OTHER", "A_6", "A_OTHER"})),
                "sum_line_revenue": round(float(g["line_revenue"].sum()), 2),
                "top_descriptions": top_descs[:300],
            }
        )
    sc_cat_df = pd.DataFrame(sc_rows).sort_values(["provisional_group", "dedup_rows"], ascending=[True, False])
    sc_cat_path = OUTPUT_DIR / "stockcode_catalogue.csv"
    sc_cat_df.to_csv(sc_cat_path, index=False)

    # StockCode pattern & group summaries
    sc_pattern_summary = (
        sc_cat_df.groupby("pattern")
        .agg(distinct_codes=("stock_norm", "count"), raw_rows=("raw_rows", "sum"), dedup_rows=("dedup_rows", "sum"), sum_line_revenue=("sum_line_revenue", "sum"))
        .reset_index()
        .to_dict(orient="records")
    )
    sc_group_summary = (
        sc_cat_df.groupby("provisional_group")
        .agg(distinct_codes=("stock_norm", "count"), raw_rows=("raw_rows", "sum"), dedup_rows=("dedup_rows", "sum"), sum_line_revenue=("sum_line_revenue", "sum"))
        .reset_index()
        .to_dict(orient="records")
    )

    # Non-standard StockCodes full list (everything not 5_DIGIT and not 5_DIGIT_1_2_ALPHA, plus any overrides)
    unusual_sc_df = sc_cat_df[sc_cat_df["provisional_group"] != "MERCHANDISE_PROVISIONAL"].sort_values("dedup_rows", ascending=False)

    # Specific requested StockCode deep dives
    target_codes = ["PADS", "S", "C2", "M", "B", "D", "POST", "DOT", "BANK CHARGES", "AMAZONFEE", "CRUK", "ADJUST", "ADJUST2", "SP1002"]
    target_mask = (
        sc_cat_df["stock_norm"].isin(target_codes)
        | sc_cat_df["stock_norm"].str.startswith("GIFT_0001_")
        | sc_cat_df["stock_norm"].str.startswith("DCGS")
        | sc_cat_df["stock_norm"].str.startswith("TEST")
    )
    target_sc_details = sc_cat_df[target_mask].sort_values("stock_norm").to_dict(orient="records")

    # Remaining UNKNOWN_OR_AMBIGUOUS codes
    unknown_sc_details = sc_cat_df[sc_cat_df["provisional_group"] == "UNKNOWN_OR_AMBIGUOUS"].sort_values("dedup_rows", ascending=False).to_dict(orient="records")

    # Detailed anomaly checks
    all_neg_price_rows = df_dedup[df_dedup["Price"] < 0][COLS + ["source_sheet", "record_class"]].copy()
    all_neg_price_rows["InvoiceDate"] = all_neg_price_rows["InvoiceDate"].astype(str)

    c_nonneg_qty_rows = df_dedup[df_dedup["inv_prefix"].str.startswith("C") & (df_dedup["Quantity"] >= 0)][COLS + ["source_sheet", "record_class"]].copy()
    c_nonneg_qty_rows["InvoiceDate"] = c_nonneg_qty_rows["InvoiceDate"].astype(str)

    c_nonpos_price_rows = df_dedup[df_dedup["inv_prefix"].str.startswith("C") & (df_dedup["Price"] <= 0)][COLS + ["source_sheet", "record_class"]].copy()
    c_nonpos_price_rows["InvoiceDate"] = c_nonpos_price_rows["InvoiceDate"].astype(str)

    non_c_neg_qty = df_dedup[(~df_dedup["inv_prefix"].str.startswith("C")) & (df_dedup["Quantity"] < 0)]
    non_c_neg_qty_summary = {
        "total_rows": int(len(non_c_neg_qty)),
        "price_zero": int((non_c_neg_qty["Price"] == 0).sum()),
        "price_pos": int((non_c_neg_qty["Price"] > 0).sum()),
        "price_neg": int((non_c_neg_qty["Price"] < 0).sum()),
        "cust_null": int(non_c_neg_qty["Customer ID"].isna().sum()),
        "top_stockcodes": non_c_neg_qty["stock_norm"].value_counts().head(15).to_dict(),
        "top_descriptions": non_c_neg_qty["Description"].fillna("<NULL>").value_counts().head(20).to_dict(),
    }

    zero_price = df_dedup[df_dedup["Price"] == 0]
    zero_price_summary = {
        "total_rows": int(len(zero_price)),
        "qty_neg": int((zero_price["Quantity"] < 0).sum()),
        "qty_zero": int((zero_price["Quantity"] == 0).sum()),
        "qty_pos": int((zero_price["Quantity"] > 0).sum()),
        "inv_c": int(zero_price["inv_prefix"].str.startswith("C").sum()),
        "cust_null": int(zero_price["Customer ID"].isna().sum()),
        "desc_null": int(zero_price["Description"].isna().sum()),
        "top_descriptions": zero_price["Description"].fillna("<NULL>").value_counts().head(20).to_dict(),
        "by_sc_group": zero_price["sc_group"].value_counts().to_dict(),
    }

    # Check Description anomalies (numeric/non-str, short, punctuation, internal keywords)
    desc_nonnull = df_dedup["Description"].dropna()
    internal_kw_pattern = re.compile(r"\b(damage[sd]?|lost|missing|check|found|wet|rusty|broken|crush|smashed|thrown|adjust|debt|wrong|test|sample|manual|sold as|display|ebay|amazon|dotcom|postage|mailout|dot|bank|discount|charity|cruk|voucher)\b", re.IGNORECASE)
    desc_suspicious_counts = (
        desc_nonnull[desc_nonnull.str.contains(r"^\?+$|\?|^\s*$", regex=True) | desc_nonnull.str.contains(internal_kw_pattern)]
        .value_counts()
        .head(30)
        .to_dict()
    )
    sc_multi_desc_raw = int((df_dedup.dropna(subset=["Description"]).groupby("stock_norm")["Description"].nunique() > 1).sum())
    sc_multi_desc_norm = int((df_dedup.dropna(subset=["Description"]).groupby("stock_norm")["desc_norm"].nunique() > 1).sum())
    sc_top_multi_desc = (
        df_dedup.dropna(subset=["Description"])
        .groupby("stock_norm")["desc_norm"]
        .agg(lambda s: sorted(set(s)))
    )
    sc_top_multi_desc_examples = {
        k: v[:5] for k, v in sc_top_multi_desc[sc_top_multi_desc.map(len) > 1].sort_index().head(15).to_dict().items()
    }

    # Business & distribution analysis on df_dedup
    valid_sale = df_dedup[df_dedup["record_class"] == "VALID_SALE"]
    cancel_ret = df_dedup[df_dedup["record_class"] == "CANCELLATION_RETURN"]

    # Daily aggregates
    daily_all = df_dedup.groupby("date").agg(
        dedup_lines=("Invoice", "size"),
        distinct_invoices_all=("Invoice", "nunique"),
        cust_null_lines=("Customer ID", lambda s: int(s.isna().sum())),
        neg_qty_lines=("Quantity", lambda s: int((s < 0).sum())),
        non_c_neg_qty_lines=("Quantity", lambda s: 0),
    )
    daily_non_c_neg = non_c_neg_qty.groupby("date").size().rename("non_c_neg_qty_lines")
    daily_all["non_c_neg_qty_lines"] = daily_non_c_neg.reindex(daily_all.index).fillna(0).astype(int)
    daily_all["cust_null_pct"] = (100.0 * daily_all["cust_null_lines"] / daily_all["dedup_lines"]).round(2)

    daily_sales = valid_sale.groupby("date").agg(
        sale_lines=("Invoice", "size"),
        sale_invoices=("Invoice", "nunique"),
        gross_qty=("Quantity", "sum"),
        gross_sales=("line_revenue", "sum"),
    )
    daily_ret = cancel_ret.groupby("date").agg(
        ret_lines=("Invoice", "size"),
        ret_invoices=("Invoice", "nunique"),
        ret_qty=("Quantity", lambda s: int(s.abs().sum())),
        ret_value=("line_revenue", lambda s: float(s.abs().sum())),
    )

    daily = daily_all.join(daily_sales, how="left").join(daily_ret, how="left").fillna(
        {"sale_lines": 0, "sale_invoices": 0, "gross_qty": 0, "gross_sales": 0.0, "ret_lines": 0, "ret_invoices": 0, "ret_qty": 0, "ret_value": 0.0}
    )
    daily["net_sales"] = daily["gross_sales"] - daily["ret_value"]
    daily["aiv"] = np.where(daily["sale_invoices"] > 0, daily["gross_sales"] / daily["sale_invoices"], np.nan)
    daily["asp"] = np.where(daily["gross_qty"] > 0, daily["gross_sales"] / daily["gross_qty"], np.nan)
    daily["weekday"] = pd.to_datetime(daily.index).day_name()
    daily["month"] = pd.to_datetime(daily.index).to_period("M").astype(str)

    # Full calendar spine check
    start_d = date(2009, 12, 1)
    end_d = date(2011, 12, 9)
    total_cal_days = (end_d - start_d).days + 1
    cal_dates = [start_d + timedelta(days=i) for i in range(total_cal_days)]
    present_dates = set(daily.index)
    missing_dates = [d for d in cal_dates if d not in present_dates]
    missing_by_wd = Counter(d.strftime("%A") for d in missing_dates)
    missing_non_sat = [{"date": d.isoformat(), "weekday": d.strftime("%A")} for d in missing_dates if d.weekday() != 5]
    sat_present = [d.isoformat() for d in present_dates if d.weekday() == 5]

    weekday_order = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    weekday_summary = (
        daily.groupby("weekday")
        .agg(
            active_days=("sale_invoices", "count"),
            avg_dedup_lines=("dedup_lines", "mean"),
            avg_sale_invoices=("sale_invoices", "mean"),
            avg_gross_sales=("gross_sales", "mean"),
            total_gross_sales=("gross_sales", "sum"),
        )
        .reindex(weekday_order)
        .fillna(0)
        .round(2)
        .reset_index()
        .to_dict(orient="records")
    )

    monthly_summary = (
        daily.groupby("month")
        .agg(
            active_days=("sale_invoices", "count"),
            dedup_lines=("dedup_lines", "sum"),
            sale_lines=("sale_lines", "sum"),
            sale_invoices=("sale_invoices", "sum"),
            gross_qty=("gross_qty", "sum"),
            ret_qty=("ret_qty", "sum"),
            gross_sales=("gross_sales", "sum"),
            ret_value=("ret_value", "sum"),
            net_sales=("net_sales", "sum"),
            cust_null_lines=("cust_null_lines", "sum"),
        )
        .reset_index()
    )
    monthly_summary["cust_null_pct"] = (100.0 * monthly_summary["cust_null_lines"] / monthly_summary["dedup_lines"]).round(2)
    monthly_summary[["gross_sales", "ret_value", "net_sales"]] = monthly_summary[["gross_sales", "ret_value", "net_sales"]].round(2)

    # Invoice-level revenue (VALID_SALE)
    inv_rev = valid_sale.groupby("Invoice")["line_revenue"].sum()
    top_sale_invoices = (
        valid_sale.groupby(["Invoice", "date", "Country"], dropna=False)
        .agg(lines=("StockCode", "size"), total_qty=("Quantity", "sum"), invoice_rev=("line_revenue", "sum"), cust=("Customer ID", "first"))
        .reset_index()
        .sort_values("invoice_rev", ascending=False)
        .head(15)
    )
    top_sale_invoices["date"] = top_sale_invoices["date"].astype(str)
    top_sale_invoices["invoice_rev"] = top_sale_invoices["invoice_rev"].round(2)

    top_cancel_invoices = (
        cancel_ret.groupby(["Invoice", "date", "Country"], dropna=False)
        .agg(lines=("StockCode", "size"), total_qty=("Quantity", "sum"), cancel_val=("line_revenue", lambda s: round(float(s.abs().sum()), 2)), cust=("Customer ID", "first"))
        .reset_index()
        .sort_values("cancel_val", ascending=False)
        .head(15)
    )
    top_cancel_invoices["date"] = top_cancel_invoices["date"].astype(str)

    top_qty_pos_rows = df_dedup.sort_values("Quantity", ascending=False).head(15)[COLS + ["record_class", "line_revenue"]].copy()
    top_qty_pos_rows["InvoiceDate"] = top_qty_pos_rows["InvoiceDate"].astype(str)
    top_qty_neg_rows = df_dedup.sort_values("Quantity", ascending=True).head(15)[COLS + ["record_class", "line_revenue"]].copy()
    top_qty_neg_rows["InvoiceDate"] = top_qty_neg_rows["InvoiceDate"].astype(str)
    top_price_pos_rows = df_dedup.sort_values("Price", ascending=False).head(15)[COLS + ["record_class", "line_revenue"]].copy()
    top_price_pos_rows["InvoiceDate"] = top_price_pos_rows["InvoiceDate"].astype(str)

    neg_net_days = daily[daily["net_sales"] < 0].reset_index()[["date", "sale_invoices", "gross_sales", "ret_value", "net_sales", "ret_qty"]].copy()
    neg_net_days["date"] = neg_net_days["date"].astype(str)
    neg_net_days[["gross_sales", "ret_value", "net_sales"]] = neg_net_days[["gross_sales", "ret_value", "net_sales"]].round(2)

    # Top gross sales & return days
    top_gross_days = daily.sort_values("gross_sales", ascending=False).head(10).reset_index()[["date", "weekday", "sale_invoices", "gross_qty", "gross_sales", "ret_value", "net_sales"]]
    top_gross_days["date"] = top_gross_days["date"].astype(str)
    top_gross_days[["gross_sales", "ret_value", "net_sales"]] = top_gross_days[["gross_sales", "ret_value", "net_sales"]].round(2)

    top_ret_days = daily.sort_values("ret_value", ascending=False).head(10).reset_index()[["date", "weekday", "ret_invoices", "ret_qty", "ret_value", "gross_sales", "net_sales"]]
    top_ret_days["date"] = top_ret_days["date"].astype(str)
    top_ret_days[["gross_sales", "ret_value", "net_sales"]] = top_ret_days[["gross_sales", "ret_value", "net_sales"]].round(2)

    # Country table (full on df_dedup + valid_sale revenue)
    country_all = df_dedup.groupby("country_norm", dropna=False).agg(
        dedup_rows=("Invoice", "size"),
        distinct_invoices=("Invoice", "nunique"),
        distinct_customers=("Customer ID", lambda s: int(s.dropna().nunique())),
        cust_null_pct=("Customer ID", lambda s: round(100.0 * s.isna().mean(), 2)),
    )
    country_vs = valid_sale.groupby("country_norm").agg(
        valid_sale_rows=("Invoice", "size"),
        gross_sales=("line_revenue", "sum"),
    )
    country_tbl = country_all.join(country_vs, how="left").fillna({"valid_sale_rows": 0, "gross_sales": 0.0}).sort_values("dedup_rows", ascending=False).reset_index()
    country_tbl["row_pct"] = (100.0 * country_tbl["dedup_rows"] / len(df_dedup)).round(3)
    country_tbl["gross_sales"] = country_tbl["gross_sales"].round(2)
    country_tbl["sales_pct"] = (100.0 * country_tbl["gross_sales"] / valid_sale["line_revenue"].sum()).round(3)

    # Customer ID missingness by record_class
    cust_null_by_class = (
        df_dedup.groupby("record_class")
        .agg(rows=("Customer ID", "size"), null_cust=("Customer ID", lambda s: int(s.isna().sum())))
        .reset_index()
    )
    cust_null_by_class["null_pct"] = (100.0 * cust_null_by_class["null_cust"] / cust_null_by_class["rows"]).round(2)

    # Hour-of-day distribution
    hour_counts = df_dedup["InvoiceDate"].dt.hour.value_counts().sort_index().to_dict()

    # Year-1 vs Year-2 (non-overlapping full 12 months: 2009-12-01..2010-11-30 vs 2010-12-01..2011-11-30)
    y1 = daily[(daily.index >= date(2009, 12, 1)) & (daily.index <= date(2010, 11, 30))]
    y2 = daily[(daily.index >= date(2010, 12, 1)) & (daily.index <= date(2011, 11, 30))]
    yoy_comparison = {
        "y1_2009_12_to_2010_11": {
            "active_days": int(len(y1)),
            "dedup_lines": int(y1["dedup_lines"].sum()),
            "sale_invoices": int(y1["sale_invoices"].sum()),
            "gross_qty": int(y1["gross_qty"].sum()),
            "gross_sales": round(float(y1["gross_sales"].sum()), 2),
            "ret_value": round(float(y1["ret_value"].sum()), 2),
            "net_sales": round(float(y1["net_sales"].sum()), 2),
        },
        "y2_2010_12_to_2011_11": {
            "active_days": int(len(y2)),
            "dedup_lines": int(y2["dedup_lines"].sum()),
            "sale_invoices": int(y2["sale_invoices"].sum()),
            "gross_qty": int(y2["gross_qty"].sum()),
            "gross_sales": round(float(y2["gross_sales"].sum()), 2),
            "ret_value": round(float(y2["ret_value"].sum()), 2),
            "net_sales": round(float(y2["net_sales"].sum()), 2),
        },
    }

    # Sensitivity note: PENDING/UNKNOWN StockCodes revenue/qty
    pending_df = df_dedup[df_dedup["record_class"] == "PENDING_UNKNOWN_STOCKCODE"]
    pending_summary = {
        "rows": int(len(pending_df)),
        "pos_qty_pos_price_rows": int(((pending_df["Quantity"] > 0) & (pending_df["Price"] > 0)).sum()),
        "pos_qty_pos_price_sum": round(float(pending_df[(pending_df["Quantity"] > 0) & (pending_df["Price"] > 0)]["line_revenue"].sum()), 2),
        "neg_qty_rows": int((pending_df["Quantity"] < 0).sum()),
        "zero_price_rows": int((pending_df["Price"] == 0).sum()),
    }

    # High Customer ID missingness days (top 10)
    high_null_days = daily.sort_values("cust_null_pct", ascending=False).head(10).reset_index()[["date", "dedup_lines", "cust_null_lines", "cust_null_pct", "gross_sales"]]
    high_null_days["date"] = high_null_days["date"].astype(str)
    high_null_days["gross_sales"] = high_null_days["gross_sales"].round(2)

    # Low volume trading days (bottom 10 active days by sale_invoices)
    low_vol_days = daily.sort_values("sale_invoices", ascending=True).head(10).reset_index()[["date", "weekday", "dedup_lines", "sale_invoices", "gross_sales", "ret_value", "net_sales"]]
    low_vol_days["date"] = low_vol_days["date"].astype(str)
    low_vol_days[["gross_sales", "ret_value", "net_sales"]] = low_vol_days[["gross_sales", "ret_value", "net_sales"]].round(2)

    # Top-20 most frequent descriptions / values
    top_desc_count = df_dedup["Description"].fillna("<NULL>").value_counts().head(15).to_dict()

    # Check common decimal precision & ID digit distribution
    inv_prefix_dedup = df_dedup["inv_prefix"].value_counts().to_dict()

    summary = {
        "workbook": {
            "path": str(WORKBOOK_PATH.relative_to(REPO_ROOT)),
            "size_bytes": file_size,
            "sha256": file_sha256,
            "sheet_names": sheet_names,
            "sheet_meta": sheet_meta,
        },
        "per_sheet_stats": per_sheet_stats,
        "combined_raw_stats": combined_raw_stats,
        "combined_no_overlap_stats": combined_no_overlap_stats,
        "combined_dedup_stats": combined_dedup_stats,
        "data_quality_extras": {
            "non_int_quantity_count": non_int_qty,
            "non_int_customer_id_count": non_int_cust,
            "customer_id_length_counts": dict(sorted(cust_len_counts.items())),
            "non_digit_customer_id_examples": non_digit_cust_examples,
            "non_datetime_rows_sample": non_datetime_rows,
            "non_numeric_price_rows_sample": non_numeric_price_rows,
            "nonzero_second_timestamp_count": nonzero_second_count,
            "midnight_timestamp_count": midnight_dt_count,
            "price_more_than_2dp_count": non_2dp_price_count,
            "price_more_than_2dp_top_examples": dict(non_2dp_price_examples.most_common(20)),
            "non_standard_invoice_examples": dict(non_std_invoice_examples),
            "invoice_prefix_counts_dedup": inv_prefix_dedup,
            "stockcode_case_collisions": case_collisions.to_dict(orient="records"),
            "invoice_multi_country_count": inv_multi_country,
            "invoice_multi_cust_count": inv_multi_cust,
            "invoice_mixed_null_nonnull_cust_count": inv_null_and_nonnull_cust,
            "invoice_multi_date_count": inv_multi_date,
            "invoice_mixed_pos_neg_qty_count": inv_pos_and_neg_qty,
            "cust_multi_country_count": cust_multi_country,
            "cust_multi_country_examples": cust_multi_country_examples,
            "sc_multi_desc_raw_count": sc_multi_desc_raw,
            "sc_multi_desc_norm_count": sc_multi_desc_norm,
            "sc_multi_desc_examples": sc_top_multi_desc_examples,
            "suspicious_descriptions_top30": desc_suspicious_counts,
            "top15_descriptions": top_desc_count,
        },
        "overlap_and_duplicates": {
            "sheet_1": s1,
            "sheet_2": s2,
            "s1_rows_on_or_after_2010_12_10": s1_after_dec9,
            "s2_rows_before_2010_12_01": s2_before_dec1,
            "s1_total_rows": s1_total_rows,
            "s1_unique_rows": s1_unique_rows,
            "s1_within_sheet_exact_dups": s1_within_dups,
            "s1_overlap_dec1_9_rows": s1_ov_rows,
            "s1_overlap_dec1_9_unique": s1_ov_unique,
            "s1_overlap_dec1_9_within_dups": s1_ov_within_dups,
            "s2_total_rows": s2_total_rows,
            "s2_unique_rows": s2_unique_rows,
            "s2_within_sheet_exact_dups": s2_within_dups,
            "s2_overlap_dec1_9_rows": s2_ov_rows,
            "s2_overlap_dec1_9_unique": s2_ov_unique,
            "s2_overlap_dec1_9_within_dups": s2_ov_within_dups,
            "overlap_multiset_intersection_rows": int(sum(ov_intersection_multiset.values())),
            "overlap_only_s1_rows": int(sum(ov_only_s1.values())),
            "overlap_only_s2_rows": int(sum(ov_only_s2.values())),
            "overlap_only_s1_samples": only_s1_samples,
            "overlap_only_s2_samples": only_s2_samples,
            "overlap_invoices_s1_count": len(ov_inv_s1),
            "overlap_invoices_s2_count": len(ov_inv_s2),
            "overlap_invoices_only_s1": sorted(ov_inv_s1 - ov_inv_s2)[:20],
            "overlap_invoices_only_s2": sorted(ov_inv_s2 - ov_inv_s1)[:20],
            "overlap_by_date": ov_by_date.to_dict(orient="records"),
            "full_cross_sheet_intersection_rows": int(sum(full_cross_intersection.values())),
            "full_combined_total_rows": full_comb_total,
            "full_combined_unique_rows": full_comb_unique,
            "full_combined_exact_dups": full_comb_exact_dups,
            "phase0_overlap_removed_rows": overlap_removed_by_rule,
            "phase0_exact_dup_removed_after_overlap": exact_dup_removed_after_overlap,
            "phase0_final_dedup_rows": int(len(df_dedup)),
            "diff_phase0_vs_global_unique": diff_dedup_methods,
            "repeated_inv_stock_pair_count": int(len(repeated_pairs)),
            "repeated_inv_stock_extra_rows": repeated_extra_rows,
            "repeated_pairs_diff_qty": rep_diff_qty,
            "repeated_pairs_diff_price": rep_diff_price,
            "repeated_pairs_diff_timestamp": rep_diff_dt,
            "repeated_pairs_diff_desc": rep_diff_desc,
            "repeated_pairs_same_except_timestamp": rep_all_same_except_dt,
        },
        "stockcode_summary": {
            "total_distinct_norm": int(len(sc_cat_df)),
            "by_pattern": sc_pattern_summary,
            "by_provisional_group": sc_group_summary,
            "target_codes_details": target_sc_details,
            "unknown_or_ambiguous_count": len(unknown_sc_details),
            "unknown_or_ambiguous_details": unknown_sc_details,
        },
        "provisional_classification": {
            "record_class_counts": record_class_counts,
            "record_class_revenue_sum": record_class_rev_sum,
            "reconciliation_sum": int(sum(record_class_counts.values())),
            "pending_stockcode_sensitivity": pending_summary,
            "all_negative_price_rows": all_neg_price_rows.to_dict(orient="records"),
            "c_prefix_nonneg_qty_rows": c_nonneg_qty_rows.to_dict(orient="records"),
            "c_prefix_nonpos_price_rows": c_nonpos_price_rows.to_dict(orient="records"),
            "non_c_negative_quantity_summary": non_c_neg_qty_summary,
            "zero_price_summary": zero_price_summary,
        },
        "business_distributions": {
            "daily_active_days": int(len(daily)),
            "daily_summary": {
                "dedup_lines": numeric_summary(daily["dedup_lines"]),
                "sale_invoices": numeric_summary(daily["sale_invoices"]),
                "gross_sales": numeric_summary(daily["gross_sales"]),
                "net_sales": numeric_summary(daily["net_sales"]),
                "ret_value": numeric_summary(daily["ret_value"]),
                "ret_qty": numeric_summary(daily["ret_qty"]),
                "aiv": numeric_summary(daily["aiv"]),
                "asp": numeric_summary(daily["asp"]),
            },
            "valid_sale_quantity": numeric_summary(valid_sale["Quantity"]),
            "valid_sale_price": numeric_summary(valid_sale["Price"]),
            "valid_sale_invoice_revenue": numeric_summary(inv_rev),
            "cancel_quantity_abs": numeric_summary(cancel_ret["Quantity"].abs()),
            "top15_sale_invoices": top_sale_invoices.to_dict(orient="records"),
            "top15_cancel_invoices": top_cancel_invoices.to_dict(orient="records"),
            "top15_qty_positive_rows": top_qty_pos_rows.to_dict(orient="records"),
            "top15_qty_negative_rows": top_qty_neg_rows.to_dict(orient="records"),
            "top15_price_positive_rows": top_price_pos_rows.to_dict(orient="records"),
            "negative_net_sales_days": neg_net_days.to_dict(orient="records"),
            "top10_gross_sales_days": top_gross_days.to_dict(orient="records"),
            "top10_return_days": top_ret_days.to_dict(orient="records"),
            "low10_active_days": low_vol_days.to_dict(orient="records"),
            "high10_cust_null_days": high_null_days.to_dict(orient="records"),
            "cust_null_by_record_class": cust_null_by_class.to_dict(orient="records"),
            "country_table_full": country_tbl.to_dict(orient="records"),
        },
        "temporal_calendar": {
            "start_date": start_d.isoformat(),
            "end_date": end_d.isoformat(),
            "total_calendar_days": total_cal_days,
            "present_days": int(len(present_dates)),
            "missing_days_total": len(missing_dates),
            "missing_days_by_weekday": dict(missing_by_wd),
            "saturday_present_count": len(sat_present),
            "saturday_present_dates": sat_present,
            "missing_non_saturday_dates": missing_non_sat,
            "weekday_summary": weekday_summary,
            "monthly_summary": monthly_summary.to_dict(orient="records"),
            "hour_of_day_counts": {int(k): int(v) for k, v in hour_counts.items()},
            "yoy_comparison": yoy_comparison,
        },
    }

    summary_path = OUTPUT_DIR / "profile_summary.json"
    summary_path.write_text(json.dumps(summary, indent=2, default=str), encoding="utf-8")
    print(f"Wrote {summary_path}")
    print(f"Wrote {sc_cat_path} ({len(sc_cat_df):,} distinct normalized StockCodes)")

    # Generate concise, informative charts
    plt.rcParams.update({"figure.dpi": 140, "font.size": 9, "axes.grid": True, "grid.alpha": 0.25})
    d_idx = pd.to_datetime(daily.index)

    # Chart 1: Daily Volume & Provisional Gross/Net Sales
    fig, axes = plt.subplots(3, 1, figsize=(12, 8), sharex=True)
    axes[0].plot(d_idx, daily["dedup_lines"], lw=0.8, color="#1f77b4", label="Deduplicated lines")
    axes[0].set_ylabel("Lines / day")
    axes[0].set_title("Online Retail II — Daily Activity & Provisional Merchandise Sales (Overlap-Resolved, Deduplicated)")
    axes[0].legend(loc="upper left")

    axes[1].plot(d_idx, daily["sale_invoices"], lw=0.8, color="#2ca02c", label="Valid sales invoices")
    axes[1].set_ylabel("Invoices / day")
    axes[1].legend(loc="upper left")

    axes[2].plot(d_idx, daily["gross_sales"] / 1000.0, lw=0.8, color="#ff7f0e", label="Provisional gross sales (£k)")
    axes[2].plot(d_idx, daily["net_sales"] / 1000.0, lw=0.7, alpha=0.8, color="#9467bd", label="Provisional net sales (£k)")
    axes[2].axhline(0, color="black", lw=0.6, ls="--")
    axes[2].set_ylabel("£ thousands")
    axes[2].legend(loc="upper left")

    for ax in axes:
        ax.axvspan(pd.Timestamp("2010-12-01"), pd.Timestamp("2010-12-09"), color="red", alpha=0.14, label="Dec 1-9, 2010 sheet overlap" if ax == axes[0] else None)
    axes[0].legend(loc="upper left")
    axes[2].xaxis.set_major_locator(mdates.MonthLocator(interval=2))
    axes[2].xaxis.set_major_formatter(mdates.DateFormatter("%Y-%m"))
    plt.xticks(rotation=30)
    plt.tight_layout()
    fig.savefig(CHART_DIR / "daily_volume_and_revenue.png")
    plt.close(fig)

    # Chart 2: Weekday & Monthly Seasonality
    fig, axes = plt.subplots(1, 2, figsize=(13, 4.5))
    wd_df = pd.DataFrame(weekday_summary)
    colors_wd = ["#d62728" if w == "Saturday" else "#1f77b4" for w in wd_df["weekday"]]
    axes[0].bar(wd_df["weekday"].str[:3], wd_df["avg_sale_invoices"], color=colors_wd)
    axes[0].set_title("Mean Valid Sales Invoices by Weekday\n(active days only; red = Saturday)")
    axes[0].set_ylabel("Avg invoices / active day")

    m_x = range(len(monthly_summary))
    axes[1].bar(m_x, monthly_summary["gross_sales"] / 1000.0, color="#2ca02c", alpha=0.85, label="Gross sales")
    axes[1].bar(m_x, -monthly_summary["ret_value"] / 1000.0, color="#d62728", alpha=0.75, label="Returns value")
    axes[1].set_xticks(list(m_x)[::2])
    axes[1].set_xticklabels(monthly_summary["month"].iloc[::2], rotation=40, ha="right")
    axes[1].set_title("Monthly Provisional Gross Sales & Returns\n(2011-12 partial: Dec 1–9 only)")
    axes[1].set_ylabel("£ thousands")
    axes[1].axhline(0, color="black", lw=0.6)
    axes[1].legend()
    plt.tight_layout()
    fig.savefig(CHART_DIR / "weekday_and_monthly_seasonality.png")
    plt.close(fig)

    # Chart 3: Log-scale Distributions (Quantity, Price, Invoice Revenue)
    fig, axes = plt.subplots(1, 3, figsize=(13, 4))
    axes[0].hist(np.log10(valid_sale["Quantity"].clip(lower=1)), bins=40, color="#1f77b4", alpha=0.85)
    axes[0].set_title("Valid Sale Quantity (log10)")
    axes[0].set_xlabel("log10(Quantity)")
    axes[0].set_ylabel("Lines")

    axes[1].hist(np.log10(valid_sale["Price"].clip(lower=0.001)), bins=40, color="#ff7f0e", alpha=0.85)
    axes[1].set_title("Valid Sale Unit Price £ (log10)")
    axes[1].set_xlabel("log10(Price)")

    axes[2].hist(np.log10(inv_rev.clip(lower=0.01)), bins=40, color="#2ca02c", alpha=0.85)
    axes[2].set_title("Invoice Revenue £ (log10)")
    axes[2].set_xlabel("log10(Invoice Revenue)")
    plt.tight_layout()
    fig.savefig(CHART_DIR / "distributions_qty_price_invrev.png")
    plt.close(fig)

    # Chart 4: Customer ID Missingness Over Time (Monthly + Daily)
    fig, axes = plt.subplots(2, 1, figsize=(12, 6))
    axes[0].plot(d_idx, daily["cust_null_pct"], lw=0.7, color="#8c564b", alpha=0.85)
    axes[0].axhline(100.0 * df_dedup["Customer ID"].isna().mean(), color="black", ls="--", lw=0.8, label=f"Overall dedup mean ({100.0 * df_dedup['Customer ID'].isna().mean():.1f}%)")
    axes[0].set_title("Customer ID Missingness Over Time (Deduplicated)")
    axes[0].set_ylabel("Daily % missing")
    axes[0].set_ylim(0, 105)
    axes[0].legend()

    mx = range(len(monthly_summary))
    axes[1].bar(mx, monthly_summary["cust_null_pct"], color="#8c564b", alpha=0.8)
    axes[1].set_xticks(list(mx)[::2])
    axes[1].set_xticklabels(monthly_summary["month"].iloc[::2], rotation=40, ha="right")
    axes[1].set_ylabel("Monthly % missing")
    axes[1].set_ylim(0, 45)
    plt.tight_layout()
    fig.savefig(CHART_DIR / "customer_id_missingness_over_time.png")
    plt.close(fig)

    # Chart 5: Top Non-UK Countries & Provisional Record Class Breakdown
    fig, axes = plt.subplots(1, 2, figsize=(13, 4.5))
    non_uk = country_tbl[country_tbl["country_norm"] != "United Kingdom"].head(12)
    axes[0].barh(non_uk["country_norm"][::-1], non_uk["gross_sales"][::-1] / 1000.0, color="#17becf")
    axes[0].set_title("Top 12 Non-UK Countries by Provisional Gross Sales\n(UK accounts for majority separately)")
    axes[0].set_xlabel("£ thousands")

    rc_items = sorted(record_class_counts.items(), key=lambda kv: kv[1])
    rc_labels = [k for k, _ in rc_items]
    rc_vals = [v for _, v in rc_items]
    axes[1].barh(rc_labels, rc_vals, color="#9467bd")
    axes[1].set_xscale("log")
    axes[1].set_title("Provisional Record Classification (log scale, dedup rows)")
    axes[1].set_xlabel("Row count (log scale)")
    plt.tight_layout()
    fig.savefig(CHART_DIR / "country_and_record_class_breakdown.png")
    plt.close(fig)

    print(f"Wrote 5 charts to {CHART_DIR}")
    print("DONE.")


if __name__ == "__main__":
    main()

"""Read-only baseline loader & exact deterministic staging/KPI engine.

Replicates Phase 2 / Phase 6 contract semantics in exact Python Decimal
arithmetic over Phase 3 JSONL.GZ extracts or smaller synthetic fixture
directories without ever mutating the source baseline.
"""

from __future__ import annotations

import csv
import gzip
import json
import re
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml

from analytics.fault_injection.catalogue import (
    DEFAULT_CALENDAR_SEED_CSV,
    DEFAULT_CLASSIFICATION_YAML,
)

SHEET_AUTHORITY_CUTOFF = "2010-12-01T00:00:00"
MERCH_REGEX = re.compile(r"^[0-9]{5}([A-Za-z]{1,2})?$")
INVOICE_REGEX = re.compile(r"^[CA]?[0-9]{6}$")


@dataclass(frozen=True)
class ClassificationPolicy:
    """Loaded rules from analytics/config/stockcode_classification.yaml."""

    exact_rules: dict[str, tuple[str, str, str, str]]  # code -> (rule_group, status, record_class, subtype)
    prefix_rules: tuple[tuple[str, str, str, str, str], ...]
    merchandise_regex: re.Pattern[str]


def load_classification_policy(
    yaml_path: Path = DEFAULT_CLASSIFICATION_YAML,
) -> ClassificationPolicy:
    data = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
    exact_rules: dict[str, tuple[str, str, str, str]] = {}
    prefix_rules: list[tuple[str, str, str, str, str]] = []

    for item in data["confirmed_accounting"]:
        exact_rules[item["code"].upper()] = (
            "CONFIRMED_ACCOUNTING",
            item["status"],
            item["record_class"],
            item["subtype"],
        )

    for item in data["confirmed_non_merchandise"]["exact_codes"]:
        exact_rules[item["code"].upper()] = (
            "CONFIRMED_NON_MERCHANDISE",
            item["status"],
            item["record_class"],
            item["subtype"],
        )

    for item in data["confirmed_non_merchandise"]["prefix_rules"]:
        prefix_rules.append(
            (
                item["prefix"].upper(),
                "CONFIRMED_NON_MERCHANDISE",
                item["status"],
                item["record_class"],
                item["subtype"],
            )
        )

    for item in data["unresolved_codes"]["exact_codes"]:
        exact_rules[item["code"].upper()] = (
            "UNRESOLVED_CODES",
            item["status"],
            item["default_record_class"],
            item["subtype"],
        )

    for item in data["unresolved_codes"]["prefix_rules"]:
        prefix_rules.append(
            (
                item["prefix"].upper(),
                "UNRESOLVED_CODES",
                item["status"],
                item["default_record_class"],
                item["subtype"],
            )
        )

    regex_str = data["confirmed_merchandise_pattern"]["regex"]
    return ClassificationPolicy(
        exact_rules=exact_rules,
        prefix_rules=tuple(prefix_rules),
        merchandise_regex=re.compile(regex_str),
    )


def normalize_text(value: Any) -> str | None:
    if value is None:
        return None
    s = str(value).strip().upper()
    return s if s else None


def to_decimal(value: Any) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def determine_source_authority(source_sheet: str, invoice_date: str | None) -> str:
    if not invoice_date:
        return "UNRESOLVED_SOURCE_AUTHORITY"
    if source_sheet == "Year 2009-2010":
        return "AUTHORITATIVE" if invoice_date < SHEET_AUTHORITY_CUTOFF else "SUPERSEDED_BY_SHEET_AUTHORITY"
    if source_sheet == "Year 2010-2011":
        return "AUTHORITATIVE" if invoice_date >= SHEET_AUTHORITY_CUTOFF else "UNRESOLVED_SOURCE_AUTHORITY"
    return "UNRESOLVED_SOURCE_AUTHORITY"


def exact_dedup_key(row: dict[str, Any]) -> tuple[Any, ...]:
    """Exact 8-column raw-value deduplication key matching stg_online_retail_ii__source_audit."""
    price_val = to_decimal(row.get("Price"))
    return (
        row.get("Invoice"),
        row.get("StockCode"),
        row.get("Description"),
        row.get("Quantity"),
        row.get("InvoiceDate"),
        price_val,
        row.get("Customer ID"),
        row.get("Country"),
    )


def classify_record(
    row: dict[str, Any],
    policy: ClassificationPolicy,
    *,
    allow_unknown_into_valid_sale: bool = False,
    invert_writeoff_precedence: bool = False,
) -> tuple[str, str, str]:
    """Return (record_class, stockcode_status, matched_rule_group) using Phase 6 precedence."""
    inv_norm = normalize_text(row.get("Invoice"))
    sc_norm = normalize_text(row.get("StockCode"))
    inv_date = row.get("InvoiceDate")
    qty = row.get("Quantity")
    price = to_decimal(row.get("Price"))

    # Match stockcode rule
    matched_rule_group = "UNKNOWN_FALLBACK"
    sc_status = "UNKNOWN"
    if sc_norm is not None:
        if sc_norm in policy.exact_rules:
            matched_rule_group, sc_status, _, _ = policy.exact_rules[sc_norm]
        else:
            for pfx, rgroup, rstatus, _, _ in policy.prefix_rules:
                if sc_norm.startswith(pfx):
                    matched_rule_group, sc_status = rgroup, rstatus
                    break
            else:
                if policy.merchandise_regex.match(sc_norm):
                    matched_rule_group = "CONFIRMED_MERCHANDISE_PATTERN"
                    sc_status = "CONFIRMED"

    # Step 1: Structural / key / zero-quantity gate
    if (
        inv_norm is None
        or sc_norm is None
        or inv_date is None
        or qty is None
        or not isinstance(qty, int)
        or isinstance(qty, bool)
        or price is None
        or qty == 0
        or not INVOICE_REGEX.match(inv_norm)
    ):
        return ("ANOMALOUS_RECORD", sc_status, matched_rule_group)

    is_c_prefix = inv_norm.startswith("C")
    is_a_prefix = inv_norm.startswith("A")

    # Step 2: Accounting invoices, confirmed accounting codes, negative prices
    if is_a_prefix or matched_rule_group == "CONFIRMED_ACCOUNTING" or price < Decimal("0"):
        return ("ACCOUNTING_ADJUSTMENT", sc_status, matched_rule_group)

    # Step 3: Confirmed non-merchandise
    if matched_rule_group == "CONFIRMED_NON_MERCHANDISE":
        return ("NON_MERCHANDISE_FEE", sc_status, matched_rule_group)

    if invert_writeoff_precedence:
        # F13 simulated precedence bug: non-C negative-qty zero-price write-offs
        # are classified as ZERO_PRICE_LINE instead of INVENTORY_ADJUSTMENT.
        if not is_c_prefix and qty < 0 and price == Decimal("0"):
            return ("ZERO_PRICE_LINE", sc_status, matched_rule_group)
        if not is_c_prefix and qty < 0:
            return ("INVENTORY_ADJUSTMENT", sc_status, matched_rule_group)
    else:
        # Step 4: Non-C negative-quantity inventory adjustment BEFORE zero-price
        if not is_c_prefix and qty < 0:
            return ("INVENTORY_ADJUSTMENT", sc_status, matched_rule_group)

    # Step 5: Unresolved or unknown StockCodes
    if sc_status in ("UNRESOLVED", "UNKNOWN"):
        if allow_unknown_into_valid_sale and sc_status == "UNKNOWN" and not is_c_prefix and qty > 0 and price > Decimal("0"):
            return ("VALID_SALE", sc_status, matched_rule_group)
        return ("ANOMALOUS_RECORD", sc_status, matched_rule_group)

    # Step 6: Zero-price merchandise lines
    if not is_c_prefix and qty > 0 and price == Decimal("0"):
        return ("ZERO_PRICE_LINE", sc_status, matched_rule_group)

    # Step 7: C-prefix merchandise lines
    if is_c_prefix and qty < 0 and price > Decimal("0"):
        return ("CANCELLATION_RETURN", sc_status, matched_rule_group)
    if is_c_prefix:
        return ("ANOMALOUS_RECORD", sc_status, matched_rule_group)

    # Step 8: Standard positive merchandise sales
    if qty > 0 and price > Decimal("0"):
        return ("VALID_SALE", sc_status, matched_rule_group)

    return ("ANOMALOUS_RECORD", sc_status, matched_rule_group)


def load_baseline_raw_rows(baseline_dir: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Stream all JSONL.GZ files declared in manifest.json without mutating disk."""
    manifest_path = baseline_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    rows: list[dict[str, Any]] = []
    for sheet_info in manifest["validation"]["sheets"]:
        gz_path = baseline_dir / sheet_info["output_filename"]
        with gzip.open(gz_path, "rt", encoding="utf-8") as fh:
            for line in fh:
                rows.append(json.loads(line))
    return manifest, rows


def build_canonical_staging(
    raw_rows: list[dict[str, Any]],
    policy: ClassificationPolicy,
    *,
    allow_unknown_into_valid_sale: bool = False,
    invert_writeoff_precedence: bool = False,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Run sheet authority + exact 8-column dedup + 7-class classification on raw rows."""
    superseded_count = 0
    authoritative_rows: list[dict[str, Any]] = []
    for row in raw_rows:
        auth = determine_source_authority(row.get("_source_sheet", ""), row.get("InvoiceDate"))
        if auth == "SUPERSEDED_BY_SHEET_AUTHORITY":
            superseded_count += 1
        elif auth == "AUTHORITATIVE":
            authoritative_rows.append(row)

    seen_keys: set[tuple[Any, ...]] = set()
    dup_removed = 0
    canonical: list[dict[str, Any]] = []
    for row in authoritative_rows:
        k = exact_dedup_key(row)
        if k in seen_keys:
            dup_removed += 1
            continue
        seen_keys.add(k)
        rclass, sc_status, rgroup = classify_record(
            row,
            policy,
            allow_unknown_into_valid_sale=allow_unknown_into_valid_sale,
            invert_writeoff_precedence=invert_writeoff_precedence,
        )
        enriched = dict(row)
        enriched["_invoice_normalized"] = normalize_text(row.get("Invoice"))
        enriched["_stock_code_normalized"] = normalize_text(row.get("StockCode"))
        enriched["_event_date"] = str(row.get("InvoiceDate", ""))[:10]
        enriched["_record_class"] = rclass
        enriched["_stockcode_status"] = sc_status
        enriched["_matched_rule_group"] = rgroup
        canonical.append(enriched)

    stats = {
        "raw_total": len(raw_rows),
        "superseded_overlap": superseded_count,
        "authoritative_pre_dedup": len(authoritative_rows),
        "exact_duplicates_removed": dup_removed,
        "canonical_total": len(canonical),
    }
    return canonical, stats


def load_calendar_exceptions(
    csv_path: Path = DEFAULT_CALENDAR_SEED_CSV,
) -> dict[str, dict[str, Any]]:
    exceptions: dict[str, dict[str, Any]] = {}
    with csv_path.open("r", encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh):
            exceptions[row["date_day"]] = row
    return exceptions


def compute_valid_sale_kpis(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute exact Decimal KPIs for a set of VALID_SALE rows."""
    invoice_totals: dict[str, Decimal] = {}
    gross_sales = Decimal("0")
    gross_qty = 0
    for r in rows:
        qty = int(r["Quantity"])
        price = to_decimal(r["Price"])
        assert price is not None
        line_rev = (Decimal(qty) * price).quantize(Decimal("0.001"))
        inv = r.get("_invoice_normalized") or normalize_text(r.get("Invoice")) or ""
        invoice_totals[inv] = invoice_totals.get(inv, Decimal("0")) + line_rev
        gross_sales += line_rev
        gross_qty += qty

    inv_count = len(invoice_totals)
    aiv = (
        (sum(invoice_totals.values(), Decimal("0")) / Decimal(inv_count)).quantize(Decimal("0.000001"))
        if inv_count > 0
        else None
    )
    asp = (
        (gross_sales / Decimal(gross_qty)).quantize(Decimal("0.000001"))
        if gross_qty > 0
        else None
    )
    return {
        "gross_merchandise_sales": str(gross_sales.quantize(Decimal("0.001"))),
        "invoice_count": inv_count,
        "transaction_line_count": len(rows),
        "gross_quantity_sold": gross_qty,
        "average_invoice_value": str(aiv) if aiv is not None else None,
        "average_selling_price": str(asp) if asp is not None else None,
    }


def compute_return_kpis(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute exact Decimal return totals for CANCELLATION_RETURN rows."""
    ret_val = Decimal("0")
    ret_qty = 0
    for r in rows:
        qty = abs(int(r["Quantity"]))
        price = to_decimal(r["Price"])
        assert price is not None
        ret_val += (Decimal(qty) * price).quantize(Decimal("0.001"))
        ret_qty += qty
    return {
        "return_value": str(ret_val.quantize(Decimal("0.001"))),
        "returned_quantity": ret_qty,
        "return_line_count": len(rows),
    }


@dataclass(frozen=True)
class BaselineBundle:
    """Immutable in-memory view of a verified baseline snapshot."""

    aggregate_sha256: str
    manifest: dict[str, Any]
    raw_rows: tuple[dict[str, Any], ...]
    canonical_rows: tuple[dict[str, Any], ...]
    reconciliation_stats: dict[str, int]
    policy: ClassificationPolicy
    calendar_exceptions: dict[str, dict[str, Any]]


_BASELINE_CACHE: dict[str, BaselineBundle] = {}


def load_baseline_bundle(baseline_dir: Path, aggregate_sha256: str) -> BaselineBundle:
    """Load (and cache by aggregate_sha256) an immutable baseline bundle."""
    cached = _BASELINE_CACHE.get(aggregate_sha256)
    if cached is not None:
        return cached
    policy = load_classification_policy()
    manifest, raw_rows = load_baseline_raw_rows(baseline_dir)
    canonical_rows, stats = build_canonical_staging(raw_rows, policy)
    cal = load_calendar_exceptions()
    bundle = BaselineBundle(
        aggregate_sha256=aggregate_sha256,
        manifest=manifest,
        raw_rows=tuple(raw_rows),
        canonical_rows=tuple(canonical_rows),
        reconciliation_stats=stats,
        policy=policy,
        calendar_exceptions=cal,
    )
    _BASELINE_CACHE[aggregate_sha256] = bundle
    return bundle

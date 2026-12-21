"""Calendar-aware preprocessing: daily comparable KPIs, invoice revenues, NULL rates."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from analytics.fault_injection.baseline import (
    BaselineBundle,
    compute_return_kpis,
    compute_valid_sale_kpis,
    to_decimal,
)


def extract_invoice_revenues(valid_sale_rows: list[dict[str, Any]]) -> dict[str, Decimal]:
    """Aggregate exact Decimal line revenue per invoice_normalized."""
    inv_rev: dict[str, Decimal] = {}
    for r in valid_sale_rows:
        qty = int(r["Quantity"])
        price = to_decimal(r["Price"])
        if price is None:
            continue
        inv = str(r.get("_invoice_normalized") or r.get("Invoice") or "")
        inv_rev[inv] = inv_rev.get(inv, Decimal("0")) + (Decimal(qty) * price).quantize(Decimal("0.001"))
    return inv_rev


def build_daily_comparable_series(bundle: BaselineBundle) -> list[dict[str, Any]]:
    """Build chronologically ordered daily KPI + Customer ID NULL series.

    Preserves exact calendar flags:
      - Closed days (is_expected_trading_day = false): marked CLOSED, excluded from comparable baselines.
      - Special Saturday 2009-12-05: is_expected_trading_day = true, is_full_day_comparable = true.
      - Partial boundary 2011-12-09: is_partial_boundary_day = true, is_full_day_comparable = false.
    """
    by_date_valid: dict[str, list[dict[str, Any]]] = {}
    by_date_returns: dict[str, list[dict[str, Any]]] = {}
    by_date_total: dict[str, int] = {}
    by_date_null_cust: dict[str, int] = {}

    for r in bundle.canonical_rows:
        ds = r["_event_date"]
        by_date_total[ds] = by_date_total.get(ds, 0) + 1
        if r.get("Customer ID") is None:
            by_date_null_cust[ds] = by_date_null_cust.get(ds, 0) + 1
        rc = r["_record_class"]
        if rc == "VALID_SALE":
            by_date_valid.setdefault(ds, []).append(r)
        elif rc == "CANCELLATION_RETURN":
            by_date_returns.setdefault(ds, []).append(r)

    records: list[dict[str, Any]] = []
    cur = date(2009, 12, 1)
    end = date(2011, 12, 9)
    while cur <= end:
        ds = cur.isoformat()
        exc = bundle.calendar_exceptions.get(ds)
        if exc is not None:
            is_exp = exc["is_expected_trading_day"].lower() == "true"
            is_partial = exc["is_partial_boundary_day"].lower() == "true"
            is_comparable = exc["is_full_day_comparable"].lower() == "true"
            closure_status = exc["closure_status"]
        else:
            is_exp = cur.isoweekday() != 6
            is_partial = False
            is_comparable = is_exp
            closure_status = "EXPECTED_TRADING_DAY" if is_exp else "NON_TRADING_SATURDAY"

        staged_cnt = by_date_total.get(ds, 0)
        null_cust_cnt = by_date_null_cust.get(ds, 0)
        if not is_exp or staged_cnt == 0:
            records.append(
                {
                    "date_day": ds,
                    "weekday": cur.isoweekday(),
                    "closure_status": closure_status,
                    "is_expected_trading_day": is_exp,
                    "is_partial_boundary_day": is_partial,
                    "is_full_day_comparable": False,
                    "staged_record_count": staged_cnt,
                    "null_customer_id_count": null_cust_cnt,
                    "kpis": None,
                }
            )
        else:
            sales = by_date_valid.get(ds, [])
            rets = by_date_returns.get(ds, [])
            sk = compute_valid_sale_kpis(sales)
            rk = compute_return_kpis(rets)
            net_sales = (Decimal(sk["gross_merchandise_sales"]) - Decimal(rk["return_value"])).quantize(Decimal("0.001"))
            records.append(
                {
                    "date_day": ds,
                    "weekday": cur.isoweekday(),
                    "closure_status": closure_status,
                    "is_expected_trading_day": is_exp,
                    "is_partial_boundary_day": is_partial,
                    "is_full_day_comparable": is_comparable,
                    "staged_record_count": staged_cnt,
                    "null_customer_id_count": null_cust_cnt,
                    "kpis": {
                        "gross_merchandise_sales": float(sk["gross_merchandise_sales"]),
                        "net_merchandise_sales": float(net_sales),
                        "invoice_count": float(sk["invoice_count"]),
                        "transaction_line_count": float(sk["transaction_line_count"]),
                        "gross_quantity_sold": float(sk["gross_quantity_sold"]),
                        "average_invoice_value": float(sk["average_invoice_value"]) if sk["average_invoice_value"] is not None else None,
                        "average_selling_price": float(sk["average_selling_price"]) if sk["average_selling_price"] is not None else None,
                    },
                }
            )
        cur += timedelta(days=1)

    return records

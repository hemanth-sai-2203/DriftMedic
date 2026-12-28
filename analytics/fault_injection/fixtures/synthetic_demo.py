"""Compact, deterministic synthetic dataset fixture for the public Interactive Lab.

Contains ZERO private customer information and ZERO copied UCI Online Retail II
customer-level rows. Compatible with the 8-column source contract and large enough
for real Phase 12 distribution (M1/M2/M3) and NULL-rate (M5) sample-size minimums
(MIN_DISTRIBUTION_SAMPLE_SIZE = 100).
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from analytics.fault_injection.catalogue import canonical_sha256

SYNTHETIC_DATE = "2011-10-12"
SYNTHETIC_SHEET = "Year 2010-2011"
SYNTHETIC_VALID_INVOICE_COUNT = 120
SYNTHETIC_LINES_PER_INVOICE = 2
SYNTHETIC_CANCELLATION_COUNT = 12
SYNTHETIC_WRITEOFF_COUNT = 8
SYNTHETIC_FEE_COUNT = 4


def _synthetic_price(invoice_idx: int, line_idx: int) -> str:
    """Deterministic positive 2-decimal unit price spanning realistic retail tiers."""
    cents = 125 + ((invoice_idx * 137 + line_idx * 89) % 2400)
    return f"{Decimal(cents) / Decimal(100):.2f}"


def _synthetic_quantity(invoice_idx: int, line_idx: int) -> int:
    """Deterministic positive integer quantity spanning realistic order sizes."""
    return 1 + ((invoice_idx * 5 + line_idx * 3) % 24)


def _synthetic_customer_id(invoice_idx: int) -> str | None:
    """Deterministic synthetic 5-digit customer ID with ~20% expected NULL rate."""
    if invoice_idx % 5 == 0:
        return None
    return str(90001 + (invoice_idx % 60))


def build_synthetic_demo_rows() -> list[dict[str, Any]]:
    """Build 264 deterministic synthetic rows conforming to the 8-column contract.

    Breakdown:
      - 240 VALID_SALE rows across 120 distinct invoices (2 lines each)
      -  12 CANCELLATION_RETURN rows (C-prefix invoice, negative qty, positive price)
      -   8 INVENTORY_ADJUSTMENT rows (non-C invoice, negative qty, zero price)
      -   4 NON_MERCHANDISE_FEE rows (StockCode = 'POST')
    """
    rows: list[dict[str, Any]] = []
    row_num = 2

    # 120 distinct VALID_SALE invoices x 2 lines = 240 rows
    for inv_idx in range(SYNTHETIC_VALID_INVOICE_COUNT):
        invoice = f"{700000 + inv_idx}"
        cust_id = _synthetic_customer_id(inv_idx)
        hour = 9 + (inv_idx % 8)
        minute = inv_idx % 60
        ts = f"{SYNTHETIC_DATE}T{hour:02d}:{minute:02d}:00"
        for line_idx in range(SYNTHETIC_LINES_PER_INVOICE):
            code_num = 1 + ((inv_idx * 2 + line_idx) % 30)
            rows.append(
                {
                    "Invoice": invoice,
                    "StockCode": f"{91000 + code_num}",
                    "Description": f"Synthetic Retail Item {code_num:02d}",
                    "Quantity": _synthetic_quantity(inv_idx, line_idx),
                    "InvoiceDate": ts,
                    "Price": _synthetic_price(inv_idx, line_idx),
                    "Customer ID": cust_id,
                    "Country": "United Kingdom",
                    "_source_sheet": SYNTHETIC_SHEET,
                    "_source_row_number": row_num,
                }
            )
            row_num += 1

    # 12 legitimate C-prefix cancellation return rows
    for idx in range(SYNTHETIC_CANCELLATION_COUNT):
        rows.append(
            {
                "Invoice": f"C{710000 + idx}",
                "StockCode": f"{91001 + (idx % 12)}",
                "Description": f"Synthetic Retail Item {(idx % 12) + 1:02d}",
                "Quantity": -(1 + (idx % 4)),
                "InvoiceDate": f"{SYNTHETIC_DATE}T14:{idx:02d}:00",
                "Price": _synthetic_price(idx, 1),
                "Customer ID": str(90001 + idx),
                "Country": "United Kingdom",
                "_source_sheet": SYNTHETIC_SHEET,
                "_source_row_number": row_num,
            }
        )
        row_num += 1

    # 8 legitimate non-C negative-qty zero-price inventory adjustments (for F13 & C02)
    for idx in range(SYNTHETIC_WRITEOFF_COUNT):
        rows.append(
            {
                "Invoice": f"{720000 + idx}",
                "StockCode": f"{91001 + (idx % 8)}",
                "Description": "damaged stock write-off",
                "Quantity": -(2 + (idx % 5)),
                "InvoiceDate": f"{SYNTHETIC_DATE}T16:{idx:02d}:00",
                "Price": "0.000",
                "Customer ID": None,
                "Country": "United Kingdom",
                "_source_sheet": SYNTHETIC_SHEET,
                "_source_row_number": row_num,
            }
        )
        row_num += 1

    # 4 legitimate fee/postage rows
    for idx in range(SYNTHETIC_FEE_COUNT):
        rows.append(
            {
                "Invoice": f"{730000 + idx}",
                "StockCode": "POST",
                "Description": "POSTAGE",
                "Quantity": 1,
                "InvoiceDate": f"{SYNTHETIC_DATE}T17:{idx:02d}:00",
                "Price": "18.00",
                "Customer ID": str(90010 + idx),
                "Country": "United Kingdom",
                "_source_sheet": SYNTHETIC_SHEET,
                "_source_row_number": row_num,
            }
        )
        row_num += 1

    return rows


def synthetic_fixture_fingerprint(rows: list[dict[str, Any]] | None = None) -> str:
    """Return deterministic SHA-256 hex digest of the synthetic fixture."""
    return canonical_sha256(rows if rows is not None else build_synthetic_demo_rows())

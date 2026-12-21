"""Shared artifact-writing and record-identification helpers for scenario injectors."""

from __future__ import annotations

import gzip
import io
import json
from decimal import Decimal
from pathlib import Path
from typing import Any

from analytics.fault_injection.isolation import sha256_file
from analytics.fault_injection.manifests import write_deterministic_json


def row_identifier(row: dict[str, Any]) -> dict[str, Any]:
    """Return stable provenance identifier for a raw or staged row."""
    return {
        "source_sheet": row.get("_source_sheet"),
        "source_row_number": row.get("_source_row_number"),
        "invoice": row.get("Invoice"),
        "stock_code": row.get("StockCode"),
    }


def strip_enrichment(row: dict[str, Any]) -> dict[str, Any]:
    """Strip internal _* analysis fields except _source_sheet and _source_row_number."""
    keep_keys = (
        "Invoice",
        "StockCode",
        "Description",
        "Quantity",
        "InvoiceDate",
        "Price",
        "Customer ID",
        "Country",
        "_source_sheet",
        "_source_row_number",
    )
    return {k: row.get(k) for k in keep_keys if k in row or k in keep_keys[:8]}


def write_jsonl_gz_artifact(
    *,
    path: Path,
    rows: list[dict[str, Any]],
    artifact_role: str,
) -> dict[str, Any]:
    """Write rows deterministically to gzipped JSONL and return artifact metadata."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.GzipFile(filename=path, mode="wb", mtime=0) as gz_raw:
        with io.TextIOWrapper(gz_raw, encoding="utf-8", newline="\n") as fh:
            for row in rows:
                val = dict(row)
                if isinstance(val.get("Price"), Decimal):
                    val["Price"] = str(val["Price"])
                fh.write(json.dumps(val, sort_keys=True, ensure_ascii=False) + "\n")
    return {
        "artifact_role": artifact_role,
        "filename": path.name,
        "path": str(path.resolve()),
        "format": "jsonl.gz",
        "record_count": len(rows),
        "size_bytes": path.stat().st_size,
        "sha256": sha256_file(path),
    }


def write_json_artifact(
    *,
    path: Path,
    payload: Any,
    artifact_role: str,
    record_count: int | None = None,
) -> dict[str, Any]:
    """Write deterministic JSON artifact and return artifact metadata."""
    path.parent.mkdir(parents=True, exist_ok=True)
    digest = write_deterministic_json(path, payload)
    return {
        "artifact_role": artifact_role,
        "filename": path.name,
        "path": str(path.resolve()),
        "format": "json",
        "record_count": record_count,
        "size_bytes": path.stat().st_size,
        "sha256": digest,
    }


def oct12_raw_slice(rows: tuple[dict[str, Any], ...] | list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return deterministic Year 2010-2011 rows for reference trading day 2011-10-12."""
    return [
        r
        for r in rows
        if r.get("_source_sheet") == "Year 2010-2011"
        and str(r.get("InvoiceDate", ""))[:10] == "2011-10-12"
    ]

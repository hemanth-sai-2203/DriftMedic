"""Idempotent PostgreSQL bulk loader for Phase 3 Online Retail II raw extracts.

Streams data/processed/raw/online_retail_ii/*.jsonl.gz into raw.online_retail_ii
using PostgreSQL COPY via a typed temporary table inside a single transaction,
registering batch and file provenance in ops.ingestion_batches and
ops.ingestion_batch_files.

Strictly enforces dev-only safety checks (driftmedic_dev on Neon dev branch),
exact Decimal conversion (zero binary floats for Price), naive timestamps,
verbatim text preservation, and fail-closed idempotency.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import io
import json
import os
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_WORKBOOK_PATH = REPO_ROOT / "data" / "raw" / "online_retail_II.xlsx"
DEFAULT_RAW_DIR = REPO_ROOT / "data" / "processed" / "raw" / "online_retail_ii"
DEFAULT_ENV_FILE = REPO_ROOT / ".env.local"

EXPECTED_WORKBOOK_SHA256 = "bcbe73b35f5b7babf197fb0cb983a11f5d9ff929078d4aa53d171b1f2df2e980"
EXPECTED_DB_NAME = "driftmedic_dev"
EXPECTED_NEON_PROJECT_ID = "solitary-sound-80302801"
EXPECTED_NEON_BRANCH = "dev"
EXPECTED_SOURCE_HEADERS = (
    "Invoice",
    "StockCode",
    "Description",
    "Quantity",
    "InvoiceDate",
    "Price",
    "Customer ID",
    "Country",
)
EXPECTED_RECORD_KEYS = frozenset(EXPECTED_SOURCE_HEADERS) | {"_source_sheet", "_source_row_number"}
EXPECTED_SHEET_COUNTS = {
    "Year 2009-2010": 525_461,
    "Year 2010-2011": 541_910,
}
EXPECTED_OVERLAP_ROWS_PER_SHEET = 22_523
EXPECTED_WITHIN_SHEET_DUPS = {
    "Year 2009-2010": 6_865,
    "Year 2010-2011": 5_268,
}
PRICE_MAX_ABS = Decimal("99999999999.999")  # NUMERIC(14, 3)
PRICE_MIN_QUANTUM = Decimal("0.001")
INT32_MIN = -2_147_483_648
INT32_MAX = 2_147_483_647


class LoaderError(RuntimeError):
    """Raised when validation, identity, or load reconciliation fails."""


@dataclass(frozen=True)
class DbConfig:
    host: str
    port: int
    dbname: str
    user: str
    password: str
    sslmode: str


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for ln in path.read_text(encoding="utf-8").splitlines():
        s = ln.strip()
        if s and not s.startswith("#") and "=" in s:
            k, v = s.split("=", 1)
            values[k.strip()] = v.strip().strip('"').strip("'")
    return values


def resolve_db_config(env: dict[str, str] | None = None, verified_dev_host: str | None = None) -> DbConfig:
    src = os.environ if env is None else env
    required = [
        "DBT_POSTGRES_HOST",
        "DBT_POSTGRES_PORT",
        "DBT_POSTGRES_DB",
        "DBT_POSTGRES_USER",
        "DBT_POSTGRES_PASSWORD",
        "DBT_POSTGRES_SSLMODE",
    ]
    missing = [k for k in required if not src.get(k)]
    if missing:
        raise LoaderError(f"Missing required database environment variables: {missing}")

    dbname = src["DBT_POSTGRES_DB"].strip()
    if dbname != EXPECTED_DB_NAME:
        raise LoaderError(
            f"Refusing to load into database {dbname!r}; only {EXPECTED_DB_NAME!r} is permitted."
        )

    host = src["DBT_POSTGRES_HOST"].strip()
    if "-pooler" in host:
        raise LoaderError("Refusing pooled Neon endpoint; use direct unpooled dev connection.")
    if verified_dev_host is not None and host != verified_dev_host:
        raise LoaderError("Configured DBT_POSTGRES_HOST does not match verified Neon dev endpoint.")

    sslmode = src["DBT_POSTGRES_SSLMODE"].strip()
    if sslmode != "require":
        raise LoaderError(f"Expected DBT_POSTGRES_SSLMODE='require' for Neon dev, got {sslmode!r}.")

    try:
        port = int(src["DBT_POSTGRES_PORT"])
    except ValueError as exc:
        raise LoaderError(f"Invalid DBT_POSTGRES_PORT: {src['DBT_POSTGRES_PORT']!r}") from exc

    return DbConfig(
        host=host,
        port=port,
        dbname=dbname,
        user=src["DBT_POSTGRES_USER"],
        password=src["DBT_POSTGRES_PASSWORD"],
        sslmode=sslmode,
    )


def fetch_verified_dev_host() -> str:
    """Retrieve direct unpooled host for Neon dev branch without printing credentials."""
    cmd = [
        "neon.cmd" if os.name == "nt" else "neon",
        "connection-string",
        EXPECTED_NEON_BRANCH,
        "--project-id",
        EXPECTED_NEON_PROJECT_ID,
        "--database-name",
        EXPECTED_DB_NAME,
    ]
    try:
        cs = subprocess.check_output(cmd, text=True, stderr=subprocess.PIPE).strip()
    except (OSError, subprocess.CalledProcessError) as exc:
        raise LoaderError(f"Could not verify Neon dev connection host via CLI: {exc}") from exc
    host = urlparse(cs).hostname or ""
    if not host or "-pooler" in host:
        raise LoaderError("Neon CLI did not return a valid direct unpooled dev hostname.")
    return host


# --- Exact Value Conversion Rules (Contract Section 4 & Loader Section 7) ---


def convert_text_identifier(value: Any, field_name: str) -> str | None:
    """Preserve strings verbatim; convert exact integer IDs without '.0'; reject floats/bools."""
    if value is None:
        return None
    if isinstance(value, bool):
        raise LoaderError(f"Unexpected boolean for identifier {field_name}: {value!r}")
    if isinstance(value, int):
        return str(value)
    if isinstance(value, Decimal):
        if value != value.to_integral_value():
            raise LoaderError(f"Non-integral numeric identifier in {field_name}: {value!r}")
        return str(int(value))
    if isinstance(value, float):
        raise LoaderError(f"Float identifier rejected in {field_name}: {value!r}")
    if isinstance(value, str):
        return value
    raise LoaderError(f"Unsupported type {type(value).__name__} for identifier {field_name}.")


def convert_description_or_country(value: Any, field_name: str) -> str | None:
    if value is None:
        return None
    if isinstance(value, bool):
        raise LoaderError(f"Unexpected boolean in {field_name}: {value!r}")
    if isinstance(value, int):
        return str(value)
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, str):
        return value
    raise LoaderError(f"Unsupported type {type(value).__name__} in {field_name}.")


def convert_quantity(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise LoaderError(f"Quantity must be integer or NULL, got {type(value).__name__}: {value!r}")
    if value < INT32_MIN or value > INT32_MAX:
        raise LoaderError(f"Quantity out of INTEGER range: {value}")
    return value


def convert_price(value: Any) -> Decimal | None:
    """Exact NUMERIC(14,3) conversion with zero binary float arithmetic and zero rounding."""
    if value is None:
        return None
    if isinstance(value, bool):
        raise LoaderError(f"Price cannot be boolean: {value!r}")
    if isinstance(value, float):
        raise LoaderError("Binary float Price rejected; parse JSON using parse_float=Decimal.")
    try:
        dec = Decimal(value) if isinstance(value, int) else value if isinstance(value, Decimal) else Decimal(str(value))
    except InvalidOperation as exc:
        raise LoaderError(f"Invalid decimal Price: {value!r}") from exc
    if not dec.is_finite():
        raise LoaderError(f"Non-finite Price rejected: {value!r}")
    if abs(dec) > PRICE_MAX_ABS:
        raise LoaderError(f"Price exceeds NUMERIC(14,3) range: {dec}")
    # Reject any value with precision finer than 3 decimal places (never round/truncate)
    if dec.quantize(PRICE_MIN_QUANTUM) != dec:
        raise LoaderError(f"Price exceeds 3 decimal places (NUMERIC(14,3)): {dec}")
    return dec.normalize() if dec != 0 else Decimal("0")


def convert_invoice_date(value: Any) -> datetime | None:
    """Parse ISO-8601 naive timestamp; reject timezone-aware values."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise LoaderError(f"InvoiceDate must be ISO-8601 string or NULL, got {type(value).__name__}.")
    try:
        dt = datetime.fromisoformat(value)
    except ValueError as exc:
        raise LoaderError(f"Invalid ISO-8601 InvoiceDate: {value!r}") from exc
    if dt.tzinfo is not None:
        raise LoaderError(f"Timezone-aware InvoiceDate rejected by contract: {value!r}")
    return dt


def parse_and_convert_record(
    line: str,
    expected_sheet: str,
    line_num: int,
) -> tuple[str, int, str | None, str | None, str | None, int | None, datetime | None, Decimal | None, str | None, str | None]:
    try:
        obj = json.loads(line, parse_float=Decimal)
    except json.JSONDecodeError as exc:
        raise LoaderError(f"Invalid JSON in '{expected_sheet}' at line {line_num}: {exc}") from exc

    if not isinstance(obj, dict) or set(obj.keys()) != EXPECTED_RECORD_KEYS:
        raise LoaderError(f"Unexpected keys in '{expected_sheet}' at line {line_num}.")

    sheet = obj["_source_sheet"]
    row_num = obj["_source_row_number"]
    if sheet != expected_sheet:
        raise LoaderError(
            f"Provenance _source_sheet mismatch in '{expected_sheet}' line {line_num}: got {sheet!r}."
        )
    if isinstance(row_num, bool) or not isinstance(row_num, int) or row_num < 2:
        raise LoaderError(
            f"Invalid _source_row_number in '{expected_sheet}' line {line_num}: {row_num!r}."
        )

    return (
        sheet,
        row_num,
        convert_text_identifier(obj["Invoice"], "Invoice"),
        convert_text_identifier(obj["StockCode"], "StockCode"),
        convert_description_or_country(obj["Description"], "Description"),
        convert_quantity(obj["Quantity"]),
        convert_invoice_date(obj["InvoiceDate"]),
        convert_price(obj["Price"]),
        convert_text_identifier(obj["Customer ID"], "Customer ID"),
        convert_description_or_country(obj["Country"], "Country"),
    )


# --- Source & Manifest Validation ---


def validate_manifest_and_sources(
    raw_dir: Path = DEFAULT_RAW_DIR,
    workbook_path: Path = DEFAULT_WORKBOOK_PATH,
    expected_workbook_sha256: str = EXPECTED_WORKBOOK_SHA256,
    expected_sheet_counts: dict[str, int] | None = EXPECTED_SHEET_COUNTS,
) -> dict[str, Any]:
    if not workbook_path.is_file():
        raise LoaderError(f"Original workbook not found: {workbook_path}")
    actual_wb_hash = sha256_file(workbook_path)
    if actual_wb_hash.lower() != expected_workbook_sha256.lower():
        raise LoaderError(
            f"Workbook SHA-256 mismatch: expected {expected_workbook_sha256}, got {actual_wb_hash}."
        )

    manifest_path = raw_dir / "manifest.json"
    if not manifest_path.is_file():
        raise LoaderError(f"Manifest not found: {manifest_path}")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise LoaderError(f"Invalid manifest JSON: {exc}") from exc

    src = manifest.get("source", {})
    ext = manifest.get("extraction", {})
    val = manifest.get("validation", {})

    if src.get("sha256", "").lower() != expected_workbook_sha256.lower():
        raise LoaderError("Manifest source.sha256 does not match approved workbook SHA-256.")
    if ext.get("status") != "SUCCEEDED":
        raise LoaderError(f"Manifest extraction.status is {ext.get('status')!r}, not 'SUCCEEDED'.")
    if not (val.get("source_integrity_passed") and val.get("header_validation_passed") and val.get("overall_reconciliation_passed")):
        raise LoaderError("Manifest validation flags do not all indicate success.")
    for flag in ("deduplication_applied", "overlap_removed", "normalization_applied", "classification_applied"):
        if ext.get(flag) is not False:
            raise LoaderError(f"Raw contract violated: manifest extraction.{flag} must be False.")

    sheets = val.get("sheets", [])
    if len(sheets) != 2:
        raise LoaderError(f"Expected 2 sheet entries in manifest, found {len(sheets)}.")

    total = 0
    for s in sheets:
        sname = s["sheet_name"]
        if expected_sheet_counts is not None:
            if sname not in expected_sheet_counts:
                raise LoaderError(f"Unexpected sheet name in manifest: {sname!r}")
            if s["extracted_rows"] != expected_sheet_counts[sname]:
                raise LoaderError(
                    f"Manifest extracted_rows mismatch for '{sname}': "
                    f"expected {expected_sheet_counts[sname]}, got {s['extracted_rows']}."
                )
        fp = raw_dir / s["output_filename"]
        if not fp.is_file():
            raise LoaderError(f"Extracted file missing: {fp}")
        if fp.stat().st_size != s["output_size_bytes"]:
            raise LoaderError(
                f"Size mismatch for {fp.name}: expected {s['output_size_bytes']}, got {fp.stat().st_size}."
            )
        actual_hash = sha256_file(fp)
        if actual_hash != s["output_sha256"]:
            raise LoaderError(
                f"SHA-256 mismatch for {fp.name}: expected {s['output_sha256']}, got {actual_hash}."
            )
        # Streaming gzip EOF + JSON + schema + provenance validation
        line_count = 0
        try:
            with gzip.open(fp, mode="rt", encoding="utf-8") as fh:
                for line_num, line in enumerate(fh, start=1):
                    parse_and_convert_record(line, sname, line_num)
                    line_count += 1
        except (OSError, EOFError) as exc:
            raise LoaderError(f"Corrupt gzip stream in {fp.name}: {exc}") from exc

        if line_count != s["extracted_rows"]:
            raise LoaderError(
                f"Line count mismatch for {fp.name}: manifest={s['extracted_rows']}, actual={line_count}."
            )
        total += line_count

    if total != val.get("total_extracted_rows"):
        raise LoaderError(
            f"Total row count mismatch: sheets={total}, manifest={val.get('total_extracted_rows')}."
        )

    return manifest


def build_batch_params(manifest: dict[str, Any]) -> tuple[Any, ...]:
    src, ext, val = manifest["source"], manifest["extraction"], manifest["validation"]
    return (
        ext["batch_id"],
        src["filename"],
        src["path"],
        src["size_bytes"],
        src["sha256"],
        src["expected_total_rows"],
        val["total_extracted_rows"],
        val["total_empty_physical_rows"],
        ext["script"],
        ext["ingestion_version"],
        ext["output_format"],
        ext["compression"],
        ext["extracted_at_utc"],
        ext["status"],
        val["source_integrity_passed"],
        val["header_validation_passed"],
        val["overall_reconciliation_passed"],
        ext["deduplication_applied"],
        ext["overlap_removed"],
        ext["normalization_applied"],
        ext["classification_applied"],
    )


def build_file_params(batch_id: str, sheet_entry: dict[str, Any]) -> tuple[Any, ...]:
    return (
        batch_id,
        sheet_entry["sheet_name"],
        sheet_entry["output_filename"],
        sheet_entry["output_path"],
        sheet_entry["output_size_bytes"],
        sheet_entry["output_sha256"],
        sheet_entry["expected_rows"],
        sheet_entry["extracted_rows"],
        sheet_entry["empty_physical_rows"],
        sheet_entry["first_source_row_number"],
        sheet_entry["last_source_row_number"],
        sheet_entry["header_validation_passed"],
        sheet_entry["reconciliation_passed"],
    )


# --- Streaming COPY helper ---


class _GzipJsonlToCopyStream(io.TextIOBase):
    """Streaming CSV text adapter feeding gzip JSONL directly into psycopg2 copy_expert."""

    def __init__(self, gzip_path: Path, expected_sheet: str, batch_id: str) -> None:
        self._fh = gzip.open(gzip_path, mode="rt", encoding="utf-8")
        self._sheet = expected_sheet
        self._batch_id = batch_id
        self._buf = ""
        self._line_num = 0
        self.rows_emitted = 0

    def readable(self) -> bool:
        return True

    def read(self, size: int = -1) -> str:
        out_chunks: list[str] = []
        if self._buf:
            if size is not None and size >= 0 and len(self._buf) > size:
                chunk, self._buf = self._buf[:size], self._buf[size:]
                return chunk
            out_chunks.append(self._buf)
            self._buf = ""

        target = size if (size is not None and size >= 0) else 10**12
        cur_len = sum(len(c) for c in out_chunks)
        sio = io.StringIO()
        writer = csv.writer(sio, lineterminator="\n")

        while cur_len < target:
            line = self._fh.readline()
            if not line:
                break
            self._line_num += 1
            parsed = parse_and_convert_record(line, self._sheet, self._line_num)
            (sheet, row_num, inv, sc, desc, qty, dt, price, cust, ctry) = parsed
            sio.seek(0)
            sio.truncate(0)
            writer.writerow(
                [
                    self._batch_id,
                    sheet,
                    row_num,
                    "\\N" if inv is None else inv,
                    "\\N" if sc is None else sc,
                    "\\N" if desc is None else desc,
                    "\\N" if qty is None else qty,
                    "\\N" if dt is None else dt.isoformat(),
                    "\\N" if price is None else f"{price:f}",
                    "\\N" if cust is None else cust,
                    "\\N" if ctry is None else ctry,
                ]
            )
            encoded = sio.getvalue()
            out_chunks.append(encoded)
            cur_len += len(encoded)
            self.rows_emitted += 1

        combined = "".join(out_chunks)
        if size is not None and size >= 0 and len(combined) > size:
            self._buf = combined[size:]
            return combined[:size]
        return combined

    def close(self) -> None:
        self._fh.close()
        super().close()


def _check_existing_batch(conn: Any, manifest: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    batch_id = manifest["extraction"]["batch_id"]
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT batch_id, source_sha256, source_size_bytes, expected_total_rows,
                   extracted_total_rows, extraction_status, load_status, loaded_total_rows,
                   overall_reconciliation_passed
            FROM ops.ingestion_batches
            WHERE batch_id = %s
            """,
            (batch_id,),
        )
        row = cur.fetchone()
        if row is None:
            return "ABSENT", {}

        (
            b_id, src_sha, src_sz, exp_tot, ext_tot, ext_status, load_status, loaded_tot, overall_ok
        ) = row
        cur.execute(
            """
            SELECT source_sheet, COUNT(*), MIN(source_row_number), MAX(source_row_number)
            FROM raw.online_retail_ii
            WHERE batch_id = %s
            GROUP BY source_sheet
            ORDER BY source_sheet
            """,
            (batch_id,),
        )
        raw_by_sheet = {r[0]: {"count": r[1], "min_row": r[2], "max_row": r[3]} for r in cur.fetchall()}

        cur.execute(
            """
            SELECT source_sheet, output_sha256, output_size_bytes, extracted_rows, loaded_rows
            FROM ops.ingestion_batch_files
            WHERE batch_id = %s
            ORDER BY source_sheet
            """,
            (batch_id,),
        )
        file_meta = {
            r[0]: {"sha256": r[1], "size": r[2], "extracted": r[3], "loaded": r[4]}
            for r in cur.fetchall()
        }

    details = {
        "batch_id": b_id,
        "load_status": load_status,
        "extraction_status": ext_status,
        "loaded_total_rows": loaded_tot,
        "raw_by_sheet": raw_by_sheet,
        "file_meta": file_meta,
    }

    expected_sheets = {s["sheet_name"]: s for s in manifest["validation"]["sheets"]}
    all_valid = (
        load_status == "LOADED"
        and ext_status == "SUCCEEDED"
        and overall_ok is True
        and src_sha == manifest["source"]["sha256"]
        and src_sz == manifest["source"]["size_bytes"]
        and exp_tot == manifest["source"]["expected_total_rows"]
        and ext_tot == manifest["validation"]["total_extracted_rows"]
        and loaded_tot == manifest["validation"]["total_extracted_rows"]
        and set(file_meta.keys()) == set(expected_sheets.keys())
        and set(raw_by_sheet.keys()) == set(expected_sheets.keys())
    )
    if all_valid:
        for sname, entry in expected_sheets.items():
            fm = file_meta[sname]
            rb = raw_by_sheet[sname]
            if not (
                fm["sha256"] == entry["output_sha256"]
                and fm["size"] == entry["output_size_bytes"]
                and fm["extracted"] == entry["extracted_rows"]
                and fm["loaded"] == entry["extracted_rows"]
                and rb["count"] == entry["extracted_rows"]
                and rb["min_row"] == entry["first_source_row_number"]
                and rb["max_row"] == entry["last_source_row_number"]
            ):
                all_valid = False
                break

    return ("ALREADY_VALID" if all_valid else "INCOMPLETE_OR_MISMATCH"), details


def _verify_all_rows_streaming(conn: Any, raw_dir: Path, manifest: dict[str, Any]) -> dict[str, Any]:
    """Streaming source-to-database comparison of every row and all 8 original fields."""
    batch_id = manifest["extraction"]["batch_id"]
    checked_total = 0
    per_sheet: dict[str, int] = {}

    for entry in manifest["validation"]["sheets"]:
        sname = entry["sheet_name"]
        gz_path = raw_dir / entry["output_filename"]
        checked_sheet = 0
        with gzip.open(gz_path, mode="rt", encoding="utf-8") as fh:
            with conn.cursor(name=f"verify_{checked_total}") as cur:
                cur.itersize = 5_000
                cur.execute(
                    """
                    SELECT source_sheet, source_row_number, invoice, stock_code, description,
                           quantity, invoice_date, price, customer_id, country
                    FROM raw.online_retail_ii
                    WHERE batch_id = %s AND source_sheet = %s
                    ORDER BY source_row_number ASC
                    """,
                    (batch_id, sname),
                )
                for db_row in cur:
                    line = fh.readline()
                    if not line:
                        raise LoaderError(f"Database has extra rows beyond source file for '{sname}'.")
                    src_tuple = parse_and_convert_record(line, sname, checked_sheet + 1)
                    if db_row != src_tuple:
                        raise LoaderError(
                            f"Value mismatch in '{sname}' at source_row_number={src_tuple[1]}: "
                            f"db={db_row!r} != src={src_tuple!r}"
                        )
                    checked_sheet += 1
                if fh.readline():
                    raise LoaderError(f"Source file has extra rows missing from DB for '{sname}'.")
        per_sheet[sname] = checked_sheet
        checked_total += checked_sheet

    return {"checked_total": checked_total, "checked_by_sheet": per_sheet}


def run_reconciliation(conn: Any, raw_dir: Path, manifest: dict[str, Any]) -> dict[str, Any]:
    """Execute full DB-side reconciliation: counts, provenance, overlap, dups, and streaming diff."""
    batch_id = manifest["extraction"]["batch_id"]
    with conn.cursor() as cur:
        # 1. Per-sheet counts, min/max row numbers, gap check
        cur.execute(
            """
            SELECT source_sheet, COUNT(*), MIN(source_row_number), MAX(source_row_number),
                   COUNT(DISTINCT source_row_number)
            FROM raw.online_retail_ii
            WHERE batch_id = %s
            GROUP BY source_sheet
            ORDER BY source_sheet
            """,
            (batch_id,),
        )
        sheet_rows = cur.fetchall()
        counts_by_sheet = {}
        for sname, cnt, min_r, max_r, dist_r in sheet_rows:
            expected_entry = next(s for s in manifest["validation"]["sheets"] if s["sheet_name"] == sname)
            if not (
                cnt == expected_entry["extracted_rows"]
                and dist_r == cnt
                and min_r == expected_entry["first_source_row_number"]
                and max_r == expected_entry["last_source_row_number"]
                and (max_r - min_r + 1) == cnt
            ):
                raise LoaderError(f"Provenance range/gap check failed for '{sname}'.")
            counts_by_sheet[sname] = {"count": cnt, "min_row": min_r, "max_row": max_r}

        total_rows = sum(v["count"] for v in counts_by_sheet.values())
        if total_rows != manifest["validation"]["total_extracted_rows"]:
            raise LoaderError(f"Total raw rows mismatch: {total_rows}")

        # 2. December 1-9, 2010 overlap preserved in BOTH sheets
        cur.execute(
            """
            SELECT source_sheet, COUNT(*)
            FROM raw.online_retail_ii
            WHERE batch_id = %s
              AND invoice_date >= TIMESTAMP '2010-12-01 00:00:00'
              AND invoice_date <  TIMESTAMP '2010-12-10 00:00:00'
            GROUP BY source_sheet
            ORDER BY source_sheet
            """,
            (batch_id,),
        )
        overlap_counts = dict(cur.fetchall())
        for sname in EXPECTED_SHEET_COUNTS:
            if overlap_counts.get(sname) != EXPECTED_OVERLAP_ROWS_PER_SHEET:
                raise LoaderError(
                    f"December 2010 overlap mismatch for '{sname}': {overlap_counts.get(sname)}"
                )

        # 3. Within-sheet exact duplicates preserved
        dup_counts: dict[str, int] = {}
        for sname, expected_dups in EXPECTED_WITHIN_SHEET_DUPS.items():
            cur.execute(
                """
                WITH grouped AS (
                    SELECT COUNT(*) AS cnt
                    FROM raw.online_retail_ii
                    WHERE batch_id = %s AND source_sheet = %s
                    GROUP BY invoice, stock_code, description, quantity,
                             invoice_date, price, customer_id, country
                )
                SELECT COALESCE(SUM(cnt - 1), 0)::bigint FROM grouped WHERE cnt > 1
                """,
                (batch_id, sname),
            )
            actual_dups = int(cur.fetchone()[0])
            if actual_dups != expected_dups:
                raise LoaderError(
                    f"Within-sheet exact duplicates mismatch for '{sname}': "
                    f"expected {expected_dups}, got {actual_dups}."
                )
            dup_counts[sname] = actual_dups

    value_check = _verify_all_rows_streaming(conn, raw_dir, manifest)
    return {
        "counts_by_sheet": counts_by_sheet,
        "total_rows": total_rows,
        "overlap_dec_1_9_2010": overlap_counts,
        "within_sheet_exact_duplicates": dup_counts,
        "streaming_value_comparison": value_check,
    }


def load_into_postgres(
    conn: Any,
    raw_dir: Path,
    manifest: dict[str, Any],
    reconcile: bool = True,
) -> dict[str, Any]:
    """Perform transactional idempotent COPY bulk load into raw.online_retail_ii."""
    batch_id = manifest["extraction"]["batch_id"]
    with conn.cursor() as cur:
        cur.execute("SELECT current_database()")
        active_db = cur.fetchone()[0]
        if active_db != EXPECTED_DB_NAME:
            raise LoaderError(f"SAFETY ABORT: current_database() is {active_db!r}, expected {EXPECTED_DB_NAME!r}.")

    status, details = _check_existing_batch(conn, manifest)
    if status == "ALREADY_VALID":
        return {"action": "SKIPPED_ALREADY_VALID", "details": details}
    if status == "INCOMPLETE_OR_MISMATCH":
        raise LoaderError(f"Incomplete or mismatched batch already exists (fail-closed): {details}")

    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO ops.ingestion_batches (
                    batch_id, source_filename, source_path, source_size_bytes, source_sha256,
                    expected_total_rows, extracted_total_rows, total_empty_physical_rows,
                    ingestion_script, ingestion_version, output_format, compression,
                    extracted_at_utc, extraction_status, source_integrity_passed,
                    header_validation_passed, overall_reconciliation_passed,
                    deduplication_applied, overlap_removed, normalization_applied,
                    classification_applied, load_status
                ) VALUES (
                    %s, %s, %s, %s, %s,
                    %s, %s, %s,
                    %s, %s, %s, %s,
                    %s, %s, %s,
                    %s, %s,
                    %s, %s, %s,
                    %s, 'LOADING'
                )
                """,
                build_batch_params(manifest),
            )
            for entry in manifest["validation"]["sheets"]:
                cur.execute(
                    """
                    INSERT INTO ops.ingestion_batch_files (
                        batch_id, source_sheet, output_filename, output_path,
                        output_size_bytes, output_sha256, expected_rows, extracted_rows,
                        empty_physical_rows, first_source_row_number, last_source_row_number,
                        header_validation_passed, reconciliation_passed
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    build_file_params(batch_id, entry),
                )

            cur.execute(
                """
                CREATE TEMP TABLE tmp_online_retail_ii_load (
                    batch_id          TEXT,
                    source_sheet      TEXT,
                    source_row_number INTEGER,
                    invoice           TEXT,
                    stock_code        TEXT,
                    description       TEXT,
                    quantity          INTEGER,
                    invoice_date      TIMESTAMP WITHOUT TIME ZONE,
                    price             NUMERIC(14, 3),
                    customer_id       TEXT,
                    country           TEXT
                ) ON COMMIT DROP
                """
            )

            loaded_by_sheet: dict[str, int] = {}
            for entry in manifest["validation"]["sheets"]:
                sname = entry["sheet_name"]
                gz_path = raw_dir / entry["output_filename"]
                stream = _GzipJsonlToCopyStream(gz_path, sname, batch_id)
                try:
                    cur.copy_expert(
                        """
                        COPY tmp_online_retail_ii_load (
                            batch_id, source_sheet, source_row_number,
                            invoice, stock_code, description, quantity,
                            invoice_date, price, customer_id, country
                        ) FROM STDIN WITH (FORMAT csv, NULL '\\N')
                        """,
                        stream,
                    )
                finally:
                    stream.close()
                if stream.rows_emitted != entry["extracted_rows"]:
                    raise LoaderError(
                        f"COPY emitted {stream.rows_emitted} rows for '{sname}', "
                        f"expected {entry['extracted_rows']}."
                    )
                loaded_by_sheet[sname] = stream.rows_emitted

            cur.execute(
                """
                INSERT INTO raw.online_retail_ii (
                    batch_id, source_sheet, source_row_number,
                    invoice, stock_code, description, quantity,
                    invoice_date, price, customer_id, country
                )
                SELECT
                    batch_id, source_sheet, source_row_number,
                    invoice, stock_code, description, quantity,
                    invoice_date, price, customer_id, country
                FROM tmp_online_retail_ii_load
                """
            )

            for sname, cnt in loaded_by_sheet.items():
                cur.execute(
                    """
                    UPDATE ops.ingestion_batch_files
                    SET loaded_rows = %s, loaded_at_utc = NOW()
                    WHERE batch_id = %s AND source_sheet = %s
                    """,
                    (cnt, batch_id, sname),
                )

            total_loaded = sum(loaded_by_sheet.values())
            if total_loaded != manifest["validation"]["total_extracted_rows"]:
                raise LoaderError(f"Loaded total {total_loaded} != manifest total.")

            cur.execute(
                """
                UPDATE ops.ingestion_batches
                SET load_status = 'LOADED', loaded_total_rows = %s, loaded_at_utc = NOW()
                WHERE batch_id = %s
                """,
                (total_loaded, batch_id),
            )

        conn.commit()
    except Exception:
        conn.rollback()
        raise

    reconciliation = run_reconciliation(conn, raw_dir, manifest) if reconcile else None
    return {
        "action": "LOADED",
        "batch_id": batch_id,
        "loaded_by_sheet": loaded_by_sheet,
        "loaded_total_rows": total_loaded,
        "reconciliation": reconciliation,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Bulk load Phase 3 Online Retail II extracts into Neon dev.")
    parser.add_argument("--raw-dir", type=Path, default=DEFAULT_RAW_DIR)
    parser.add_argument("--workbook", type=Path, default=DEFAULT_WORKBOOK_PATH)
    parser.add_argument("--env-file", type=Path, default=DEFAULT_ENV_FILE)
    args = parser.parse_args(argv)

    try:
        manifest = validate_manifest_and_sources(args.raw_dir, args.workbook)
        env = dict(os.environ)
        for k, v in load_env_file(args.env_file).items():
            env.setdefault(k, v)
        verified_host = fetch_verified_dev_host()
        cfg = resolve_db_config(env, verified_dev_host=verified_host)

        import psycopg2  # noqa: PLC0415

        conn = psycopg2.connect(
            host=cfg.host,
            port=cfg.port,
            dbname=cfg.dbname,
            user=cfg.user,
            password=cfg.password,
            sslmode=cfg.sslmode,
            connect_timeout=20,
        )
        try:
            result = load_into_postgres(conn, args.raw_dir, manifest, reconcile=True)
        finally:
            conn.close()
    except LoaderError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:  # pragma: no cover
        print(f"UNEXPECTED ERROR: {exc}", file=sys.stderr)
        return 2

    print(json.dumps(result, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

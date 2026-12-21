"""Phase 3: Reproducible, read-only raw ingestion for UCI Online Retail II.

Extracts the verified original Excel workbook verbatim into immutable,
gzip-compressed JSON Lines files (one per worksheet) plus a manifest.json.

Strictly preserves every source row and original value with zero cleaning,
normalization, overlap removal, deduplication, or classification.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import math
import os
import shutil
import sys
import tempfile
from dataclasses import dataclass
from datetime import date, datetime, time, timezone
from pathlib import Path
from typing import Any, Callable

import openpyxl

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SOURCE_PATH = REPO_ROOT / "data" / "raw" / "online_retail_II.xlsx"
DEFAULT_OUTPUT_DIR = REPO_ROOT / "data" / "processed" / "raw" / "online_retail_ii"

INGESTION_SCRIPT_NAME = "analytics/ingest_online_retail_ii.py"
INGESTION_VERSION = "1.0.0"
PROVENANCE_SHEET_FIELD = "_source_sheet"
PROVENANCE_ROW_FIELD = "_source_row_number"
OUTPUT_FORMAT = "jsonl"
OUTPUT_COMPRESSION = "gzip"
MANIFEST_FILENAME = "manifest.json"
MAX_EMPTY_ROW_SAMPLES = 100


@dataclass(frozen=True)
class SheetSpec:
    sheet_name: str
    output_filename: str
    expected_rows: int


@dataclass(frozen=True)
class WorkbookContract:
    source_filename: str
    expected_size_bytes: int
    expected_sha256: str
    expected_headers: tuple[str, ...]
    sheets: tuple[SheetSpec, ...]
    batch_id_prefix: str = "online_retail_ii_raw"

    @property
    def expected_total_rows(self) -> int:
        return sum(s.expected_rows for s in self.sheets)


DEFAULT_CONTRACT = WorkbookContract(
    source_filename="online_retail_II.xlsx",
    expected_size_bytes=45_622_278,
    expected_sha256="bcbe73b35f5b7babf197fb0cb983a11f5d9ff929078d4aa53d171b1f2df2e980",
    expected_headers=(
        "Invoice",
        "StockCode",
        "Description",
        "Quantity",
        "InvoiceDate",
        "Price",
        "Customer ID",
        "Country",
    ),
    sheets=(
        SheetSpec("Year 2009-2010", "year_2009_2010.jsonl.gz", 525_461),
        SheetSpec("Year 2010-2011", "year_2010_2011.jsonl.gz", 541_910),
    ),
)


class IngestionError(RuntimeError):
    """Raised when source integrity, header, or reconciliation validation fails."""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def serialize_cell_value(value: Any) -> Any:
    """Serialize raw Excel cell values losslessly to strict JSON-compatible values."""
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            raise IngestionError(f"Non-finite floating-point cell value encountered: {value!r}")
        return value
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, (date, time)):
        return value.isoformat()
    if isinstance(value, str):
        return value
    raise IngestionError(f"Unsupported Excel cell value type {type(value).__name__}: {value!r}")


def derive_batch_id(contract: WorkbookContract, source_sha256: str) -> str:
    return f"{contract.batch_id_prefix}_{source_sha256[:12]}"


def validate_source_integrity(source_path: Path, contract: WorkbookContract) -> tuple[int, str]:
    """Confirm workbook exists and matches approved contract size and SHA-256."""
    if not source_path.is_file():
        raise IngestionError(f"Source workbook not found: {source_path}")

    actual_size = source_path.stat().st_size
    actual_sha256 = sha256_file(source_path)

    if actual_size != contract.expected_size_bytes:
        raise IngestionError(
            f"Source workbook size mismatch for {source_path.name}: "
            f"expected {contract.expected_size_bytes} bytes, got {actual_size} bytes."
        )
    if actual_sha256.lower() != contract.expected_sha256.lower():
        raise IngestionError(
            f"Source workbook SHA-256 mismatch for {source_path.name}: "
            f"expected {contract.expected_sha256}, got {actual_sha256}."
        )
    return actual_size, actual_sha256


def _normalize_row_width(raw_row: tuple[Any, ...] | None, expected_width: int, sheet_name: str, row_num: int) -> tuple[Any, ...]:
    if raw_row is None:
        return (None,) * expected_width
    if len(raw_row) < expected_width:
        return raw_row + (None,) * (expected_width - len(raw_row))
    if len(raw_row) > expected_width:
        trailing = raw_row[expected_width:]
        if any(cell is not None for cell in trailing):
            raise IngestionError(
                f"Sheet '{sheet_name}' row {row_num} has non-empty cells beyond expected "
                f"{expected_width} columns: {raw_row!r}"
            )
        return raw_row[:expected_width]
    return raw_row


def _validate_headers(header_row: tuple[Any, ...] | None, expected_headers: tuple[str, ...], sheet_name: str) -> None:
    if header_row is None:
        raise IngestionError(f"Sheet '{sheet_name}' is empty (missing header row).")
    padded = _normalize_row_width(header_row, len(expected_headers), sheet_name, 1)
    if tuple(padded) != expected_headers:
        raise IngestionError(
            f"Header mismatch in sheet '{sheet_name}': "
            f"expected {list(expected_headers)!r}, got {list(padded)!r}."
        )


def _format_output_path(path: Path) -> str:
    try:
        return path.resolve().relative_to(REPO_ROOT.resolve()).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def verify_existing_extraction(
    output_dir: Path,
    contract: WorkbookContract,
    source_size: int,
    source_sha256: str,
) -> tuple[bool, str]:
    """Check whether manifest and all output files match the verified source contract."""
    manifest_path = output_dir / MANIFEST_FILENAME
    if not manifest_path.is_file():
        return False, "manifest.json is missing"

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return False, f"manifest.json is unreadable or invalid JSON ({exc})"

    expected_batch_id = derive_batch_id(contract, source_sha256)
    src = manifest.get("source", {})
    ext = manifest.get("extraction", {})
    val = manifest.get("validation", {})

    if ext.get("status") != "SUCCEEDED":
        return False, f"manifest status is {ext.get('status')!r}, not 'SUCCEEDED'"
    if ext.get("ingestion_version") != INGESTION_VERSION:
        return False, (
            f"manifest ingestion_version {ext.get('ingestion_version')!r} "
            f"does not match {INGESTION_VERSION!r}"
        )
    if ext.get("batch_id") != expected_batch_id:
        return False, f"manifest batch_id {ext.get('batch_id')!r} != {expected_batch_id!r}"
    if src.get("sha256") != source_sha256 or src.get("size_bytes") != source_size:
        return False, "manifest source fingerprint does not match workbook"
    if src.get("headers") != list(contract.expected_headers):
        return False, "manifest headers do not match contract"
    if not val.get("overall_reconciliation_passed", False):
        return False, "manifest overall reconciliation did not pass"
    if val.get("total_extracted_rows") != contract.expected_total_rows:
        return False, (
            f"manifest total_extracted_rows {val.get('total_extracted_rows')!r} "
            f"!= {contract.expected_total_rows}"
        )

    sheets_meta = {s.get("sheet_name"): s for s in val.get("sheets", [])}
    for spec in contract.sheets:
        entry = sheets_meta.get(spec.sheet_name)
        if not entry:
            return False, f"manifest missing entry for sheet '{spec.sheet_name}'"
        if entry.get("extracted_rows") != spec.expected_rows:
            return False, (
                f"manifest row count mismatch for sheet '{spec.sheet_name}': "
                f"{entry.get('extracted_rows')!r} != {spec.expected_rows}"
            )
        out_file = output_dir / spec.output_filename
        if not out_file.is_file():
            return False, f"output file missing: {spec.output_filename}"
        actual_size = out_file.stat().st_size
        if actual_size != entry.get("output_size_bytes"):
            return False, (
                f"size mismatch for {spec.output_filename}: "
                f"expected {entry.get('output_size_bytes')}, got {actual_size}"
            )
        actual_hash = sha256_file(out_file)
        if actual_hash != entry.get("output_sha256"):
            return False, f"SHA-256 mismatch for {spec.output_filename}"

    return True, "existing extraction verified against manifest and checksums"


def _validate_temp_jsonl_gz(path: Path, expected_rows: int, expected_keys: set[str], sheet_name: str) -> None:
    """Re-read a completed temp gzip JSONL file to confirm decompression, JSON, keys, and count."""
    count = 0
    try:
        with gzip.open(path, mode="rt", encoding="utf-8") as fh:
            for line_num, line in enumerate(fh, start=1):
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise IngestionError(
                        f"Invalid JSON in temp output for '{sheet_name}' at line {line_num}: {exc}"
                    ) from exc
                if not isinstance(obj, dict) or set(obj.keys()) != expected_keys:
                    raise IngestionError(
                        f"Unexpected record schema in temp output for '{sheet_name}' at line {line_num}."
                    )
                if obj.get(PROVENANCE_SHEET_FIELD) != sheet_name:
                    raise IngestionError(
                        f"Provenance sheet mismatch in temp output for '{sheet_name}' at line {line_num}."
                    )
                count += 1
    except (OSError, EOFError) as exc:
        raise IngestionError(f"Corrupt gzip stream in temp output for '{sheet_name}': {exc}") from exc

    if count != expected_rows:
        raise IngestionError(
            f"Reconciled line count mismatch for '{sheet_name}': "
            f"expected {expected_rows}, validated {count}."
        )


def run_ingestion(
    source_path: Path = DEFAULT_SOURCE_PATH,
    output_dir: Path = DEFAULT_OUTPUT_DIR,
    contract: WorkbookContract = DEFAULT_CONTRACT,
    _post_sheet_hook: Callable[[str, Path], None] | None = None,
) -> dict[str, Any]:
    """Run verified, idempotent, failure-safe raw ingestion.

    Returns a status dict with key 'action' in {'SKIPPED_ALREADY_VALID', 'EXTRACTED'}.
    """
    source_size, source_sha256 = validate_source_integrity(source_path, contract)
    batch_id = derive_batch_id(contract, source_sha256)

    is_valid, reason = verify_existing_extraction(output_dir, contract, source_size, source_sha256)
    if is_valid:
        return {
            "action": "SKIPPED_ALREADY_VALID",
            "reason": reason,
            "batch_id": batch_id,
            "output_dir": _format_output_path(output_dir),
            "total_extracted_rows": contract.expected_total_rows,
        }

    output_dir.mkdir(parents=True, exist_ok=True)
    tmp_dir = Path(tempfile.mkdtemp(prefix=".tmp_ingest_", dir=str(output_dir)))
    expected_keys = set(contract.expected_headers) | {PROVENANCE_SHEET_FIELD, PROVENANCE_ROW_FIELD}
    expected_sheet_names = [s.sheet_name for s in contract.sheets]
    sheet_results: list[dict[str, Any]] = []
    temp_outputs: dict[str, Path] = {}
    total_extracted = 0
    total_empty_physical_rows = 0

    try:
        wb = openpyxl.load_workbook(source_path, read_only=True, data_only=True)
        try:
            actual_sheet_names = list(wb.sheetnames)
            if actual_sheet_names != expected_sheet_names:
                raise IngestionError(
                    f"Worksheet list mismatch: expected {expected_sheet_names!r}, "
                    f"got {actual_sheet_names!r}."
                )

            header_validation_passed = True
            for spec in contract.sheets:
                ws = wb[spec.sheet_name]
                rows_iter = enumerate(ws.iter_rows(values_only=True), start=1)
                try:
                    header_row_num, header_vals = next(rows_iter)
                except StopIteration as exc:
                    raise IngestionError(f"Sheet '{spec.sheet_name}' contains no rows.") from exc
                if header_row_num != 1:
                    raise IngestionError(
                        f"Expected header at row 1 in sheet '{spec.sheet_name}', got row {header_row_num}."
                    )
                _validate_headers(header_vals, contract.expected_headers, spec.sheet_name)

                tmp_out = tmp_dir / spec.output_filename
                temp_outputs[spec.output_filename] = tmp_out

                extracted_rows = 0
                empty_rows: list[int] = []
                empty_count = 0
                first_row_num: int | None = None
                last_row_num: int | None = None

                with tmp_out.open("wb") as raw_fh:
                    with gzip.GzipFile(
                        filename="",
                        mode="wb",
                        fileobj=raw_fh,
                        compresslevel=6,
                        mtime=0,
                    ) as gz_fh:
                        for excel_row_num, raw_vals in rows_iter:
                            row_vals = _normalize_row_width(
                                raw_vals, len(contract.expected_headers), spec.sheet_name, excel_row_num
                            )
                            if all(cell is None for cell in row_vals):
                                empty_count += 1
                                if len(empty_rows) < MAX_EMPTY_ROW_SAMPLES:
                                    empty_rows.append(excel_row_num)
                                continue

                            record = {
                                col: serialize_cell_value(row_vals[idx])
                                for idx, col in enumerate(contract.expected_headers)
                            }
                            record[PROVENANCE_SHEET_FIELD] = spec.sheet_name
                            record[PROVENANCE_ROW_FIELD] = excel_row_num

                            line = json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n"
                            gz_fh.write(line.encode("utf-8"))

                            if first_row_num is None:
                                first_row_num = excel_row_num
                            last_row_num = excel_row_num
                            extracted_rows += 1

                if _post_sheet_hook is not None:
                    _post_sheet_hook(spec.sheet_name, tmp_out)

                if extracted_rows != spec.expected_rows:
                    raise IngestionError(
                        f"Row count mismatch in sheet '{spec.sheet_name}': "
                        f"expected {spec.expected_rows}, extracted {extracted_rows}."
                    )

                _validate_temp_jsonl_gz(tmp_out, spec.expected_rows, expected_keys, spec.sheet_name)

                out_size = tmp_out.stat().st_size
                out_sha256 = sha256_file(tmp_out)

                sheet_results.append(
                    {
                        "sheet_name": spec.sheet_name,
                        "output_filename": spec.output_filename,
                        "output_path": _format_output_path(output_dir / spec.output_filename),
                        "expected_rows": spec.expected_rows,
                        "extracted_rows": extracted_rows,
                        "empty_physical_rows": empty_count,
                        "empty_physical_row_numbers_sample": empty_rows,
                        "first_source_row_number": first_row_num,
                        "last_source_row_number": last_row_num,
                        "output_size_bytes": out_size,
                        "output_sha256": out_sha256,
                        "header_validation_passed": True,
                        "reconciliation_passed": extracted_rows == spec.expected_rows,
                    }
                )
                total_extracted += extracted_rows
                total_empty_physical_rows += empty_count
        finally:
            wb.close()

        overall_ok = (
            header_validation_passed
            and total_extracted == contract.expected_total_rows
            and all(entry["reconciliation_passed"] for entry in sheet_results)
        )
        if not overall_ok:
            raise IngestionError(
                f"Overall reconciliation failed: expected {contract.expected_total_rows}, got {total_extracted}."
            )

        manifest = {
            "source": {
                "filename": source_path.name,
                "path": _format_output_path(source_path),
                "size_bytes": source_size,
                "sha256": source_sha256,
                "worksheet_names": expected_sheet_names,
                "headers": list(contract.expected_headers),
                "expected_rows_by_sheet": {s.sheet_name: s.expected_rows for s in contract.sheets},
                "expected_total_rows": contract.expected_total_rows,
            },
            "extraction": {
                "script": INGESTION_SCRIPT_NAME,
                "ingestion_version": INGESTION_VERSION,
                "extracted_at_utc": datetime.now(timezone.utc).isoformat(),
                "batch_id": batch_id,
                "status": "SUCCEEDED",
                "output_format": OUTPUT_FORMAT,
                "compression": OUTPUT_COMPRESSION,
                "output_dir": _format_output_path(output_dir),
                "output_files": [_format_output_path(output_dir / s.output_filename) for s in contract.sheets],
                "provenance_fields": [PROVENANCE_SHEET_FIELD, PROVENANCE_ROW_FIELD],
                "deduplication_applied": False,
                "overlap_removed": False,
                "normalization_applied": False,
                "classification_applied": False,
            },
            "validation": {
                "source_integrity_passed": True,
                "header_validation_passed": header_validation_passed,
                "sheets": sheet_results,
                "total_extracted_rows": total_extracted,
                "total_empty_physical_rows": total_empty_physical_rows,
                "overall_reconciliation_passed": overall_ok,
            },
        }

        tmp_manifest = tmp_dir / MANIFEST_FILENAME
        tmp_manifest.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

        # Atomically commit data files first, manifest last.
        for spec in contract.sheets:
            os.replace(temp_outputs[spec.output_filename], output_dir / spec.output_filename)
        os.replace(tmp_manifest, output_dir / MANIFEST_FILENAME)

        return {
            "action": "EXTRACTED",
            "reason": reason,
            "batch_id": batch_id,
            "output_dir": _format_output_path(output_dir),
            "manifest_path": _format_output_path(output_dir / MANIFEST_FILENAME),
            "total_extracted_rows": total_extracted,
            "total_empty_physical_rows": total_empty_physical_rows,
            "sheets": sheet_results,
        }
    finally:
        if tmp_dir.exists():
            shutil.rmtree(tmp_dir, ignore_errors=True)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Extract verified UCI Online Retail II workbook into immutable raw JSONL.gz + manifest."
    )
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE_PATH, help="Path to source .xlsx workbook")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR, help="Output directory")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        result = run_ingestion(source_path=args.source, output_dir=args.output_dir)
    except IngestionError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:  # pragma: no cover - defensive CLI barrier
        print(f"UNEXPECTED ERROR: {exc}", file=sys.stderr)
        return 2

    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

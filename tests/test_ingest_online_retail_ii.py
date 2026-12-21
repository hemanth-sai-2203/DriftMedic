"""Unit tests for Phase 3 raw ingestion pipeline (analytics/ingest_online_retail_ii.py).

Uses tiny temporary Excel workbooks — never mutates or depends on the full production workbook.
"""

from __future__ import annotations

import gzip
import json
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

import openpyxl

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from analytics.ingest_online_retail_ii import (
    DEFAULT_CONTRACT,
    IngestionError,
    MANIFEST_FILENAME,
    SheetSpec,
    WorkbookContract,
    derive_batch_id,
    run_ingestion,
    sha256_file,
)

HEADERS = list(DEFAULT_CONTRACT.expected_headers)


def _write_fixture_workbook(
    path: Path,
    sheet1_rows: list[list[object]],
    sheet2_rows: list[list[object]],
    sheet1_headers: list[object] | None = None,
    sheet2_headers: list[object] | None = None,
    sheet1_name: str = "Year 2009-2010",
    sheet2_name: str = "Year 2010-2011",
) -> None:
    wb = openpyxl.Workbook()
    ws1 = wb.active
    ws1.title = sheet1_name
    ws1.append(HEADERS if sheet1_headers is None else sheet1_headers)
    for row in sheet1_rows:
        ws1.append(row)

    ws2 = wb.create_sheet(title=sheet2_name)
    ws2.append(HEADERS if sheet2_headers is None else sheet2_headers)
    for row in sheet2_rows:
        ws2.append(row)

    wb.save(path)
    wb.close()


def _contract_for(xlsx_path: Path, rows1: int, rows2: int) -> WorkbookContract:
    return WorkbookContract(
        source_filename=xlsx_path.name,
        expected_size_bytes=xlsx_path.stat().st_size,
        expected_sha256=sha256_file(xlsx_path),
        expected_headers=DEFAULT_CONTRACT.expected_headers,
        sheets=(
            SheetSpec("Year 2009-2010", "year_2009_2010.jsonl.gz", rows1),
            SheetSpec("Year 2010-2011", "year_2010_2011.jsonl.gz", rows2),
        ),
    )


def _read_jsonl_gz(path: Path) -> list[dict[str, object]]:
    with gzip.open(path, mode="rt", encoding="utf-8") as fh:
        return [json.loads(line) for line in fh]


class TestIngestOnlineRetailII(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)
        self.xlsx_path = self.tmp_dir / "sample.xlsx"
        self.out_dir = self.tmp_dir / "processed" / "raw" / "online_retail_ii"

        self.overlap_row = [536365, "85123A", " WHITE HEART ", 6, datetime(2010, 12, 1, 8, 26), 2.55, 17850, "United Kingdom"]
        self.s1_rows = [
            [489434, "85048", " LIGHTS ", 12, datetime(2009, 12, 1, 7, 45), 6.95, 13085, "United Kingdom"],
            [None, None, None, None, None, None, None, None],  # Empty physical Excel row 3
            ["C496350", "m", "Manual", 1, datetime(2010, 2, 1, 8, 24), 373.57, None, "United Kingdom"],
            [494914, "PADS", "PADS TO MATCH ALL CUSHIONS", 1, datetime(2010, 1, 19, 17, 4), 0.001, 16705, "United Kingdom"],
            self.overlap_row,
            self.overlap_row,  # Exact duplicate preserved
        ]
        self.s2_rows = [
            self.overlap_row,
            self.overlap_row,  # Exact duplicate preserved
            [581483, 23843, "PAPER CRAFT", 80995, datetime(2011, 12, 9, 9, 15), 2.08, 16446, "United Kingdom"],
        ]
        _write_fixture_workbook(self.xlsx_path, self.s1_rows, self.s2_rows)
        self.contract = _contract_for(self.xlsx_path, rows1=5, rows2=3)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_01_header_validation_rejects_mismatch(self) -> None:
        bad_xlsx = self.tmp_dir / "bad_header.xlsx"
        bad_headers = HEADERS[:-1] + ["Region"]
        _write_fixture_workbook(bad_xlsx, self.s1_rows[:1], self.s2_rows[:1], sheet1_headers=bad_headers)
        bad_contract = _contract_for(bad_xlsx, rows1=1, rows2=1)
        with self.assertRaises(IngestionError) as ctx:
            run_ingestion(bad_xlsx, self.out_dir, bad_contract)
        self.assertIn("Header mismatch", str(ctx.exception))
        self.assertFalse((self.out_dir / MANIFEST_FILENAME).exists())

    def test_02_source_hash_mismatch_refused(self) -> None:
        tampered = WorkbookContract(
            source_filename=self.contract.source_filename,
            expected_size_bytes=self.contract.expected_size_bytes,
            expected_sha256="0" * 64,
            expected_headers=self.contract.expected_headers,
            sheets=self.contract.sheets,
        )
        with self.assertRaises(IngestionError) as ctx:
            run_ingestion(self.xlsx_path, self.out_dir, tampered)
        self.assertIn("SHA-256 mismatch", str(ctx.exception))
        self.assertFalse(self.out_dir.exists())

    def test_03_04_05_06_extracts_both_sheets_preserving_values_provenance_and_duplicates(self) -> None:
        res = run_ingestion(self.xlsx_path, self.out_dir, self.contract)
        self.assertEqual(res["action"], "EXTRACTED")
        self.assertEqual(res["total_extracted_rows"], 8)
        self.assertEqual(res["total_empty_physical_rows"], 1)

        r1 = _read_jsonl_gz(self.out_dir / "year_2009_2010.jsonl.gz")
        r2 = _read_jsonl_gz(self.out_dir / "year_2010_2011.jsonl.gz")
        self.assertEqual(len(r1), 5)
        self.assertEqual(len(r2), 3)

        # Preservation of nulls, strings, whitespace, case, precision, ISO-8601 dates
        self.assertEqual(r1[0]["Description"], " LIGHTS ")
        self.assertEqual(r1[0]["InvoiceDate"], "2009-12-01T07:45:00")
        self.assertEqual(r1[1]["StockCode"], "m")
        self.assertIsNone(r1[1]["Customer ID"])
        self.assertEqual(r1[2]["Price"], 0.001)
        self.assertEqual(r2[2]["StockCode"], 23843)  # numeric cell stays numeric

        # Original Excel row numbers preserved across empty physical row 3
        self.assertEqual([r["_source_row_number"] for r in r1], [2, 4, 5, 6, 7])
        self.assertEqual([r["_source_row_number"] for r in r2], [2, 3, 4])
        self.assertTrue(all(r["_source_sheet"] == "Year 2009-2010" for r in r1))
        self.assertTrue(all(r["_source_sheet"] == "Year 2010-2011" for r in r2))

        # Overlap & exact duplicates preserved verbatim in both sheets
        self.assertEqual(r1[3]["Invoice"], r1[4]["Invoice"])
        self.assertEqual(r2[0]["Invoice"], r2[1]["Invoice"])
        self.assertEqual(r1[3]["Invoice"], r2[0]["Invoice"])
        self.assertEqual(set(r1[0].keys()), set(HEADERS) | {"_source_sheet", "_source_row_number"})

    def test_07_manifest_generation_and_reconciliation(self) -> None:
        run_ingestion(self.xlsx_path, self.out_dir, self.contract)
        manifest = json.loads((self.out_dir / MANIFEST_FILENAME).read_text(encoding="utf-8"))

        self.assertEqual(manifest["source"]["sha256"], self.contract.expected_sha256)
        self.assertEqual(manifest["source"]["size_bytes"], self.contract.expected_size_bytes)
        self.assertEqual(manifest["source"]["headers"], HEADERS)
        self.assertEqual(manifest["extraction"]["batch_id"], derive_batch_id(self.contract, self.contract.expected_sha256))
        self.assertEqual(manifest["extraction"]["status"], "SUCCEEDED")
        self.assertEqual(manifest["extraction"]["output_format"], "jsonl")
        self.assertEqual(manifest["extraction"]["compression"], "gzip")
        self.assertFalse(manifest["extraction"]["deduplication_applied"])
        self.assertFalse(manifest["extraction"]["overlap_removed"])

        val = manifest["validation"]
        self.assertTrue(val["overall_reconciliation_passed"])
        self.assertTrue(val["header_validation_passed"])
        self.assertTrue(val["source_integrity_passed"])
        self.assertEqual(val["total_extracted_rows"], 8)
        self.assertEqual(val["total_empty_physical_rows"], 1)
        self.assertEqual(val["sheets"][0]["empty_physical_row_numbers_sample"], [3])
        self.assertEqual(val["sheets"][0]["first_source_row_number"], 2)
        self.assertEqual(val["sheets"][0]["last_source_row_number"], 7)

        for entry in val["sheets"]:
            out_file = self.out_dir / entry["output_filename"]
            self.assertEqual(sha256_file(out_file), entry["output_sha256"])
            self.assertEqual(out_file.stat().st_size, entry["output_size_bytes"])

    def test_08_idempotent_rerun_does_not_rewrite_outputs(self) -> None:
        first = run_ingestion(self.xlsx_path, self.out_dir, self.contract)
        self.assertEqual(first["action"], "EXTRACTED")

        manifest_path = self.out_dir / MANIFEST_FILENAME
        f1 = self.out_dir / "year_2009_2010.jsonl.gz"
        mtimes_before = (manifest_path.stat().st_mtime_ns, f1.stat().st_mtime_ns)
        manifest_before = manifest_path.read_text(encoding="utf-8")

        second = run_ingestion(self.xlsx_path, self.out_dir, self.contract)
        self.assertEqual(second["action"], "SKIPPED_ALREADY_VALID")
        self.assertEqual((manifest_path.stat().st_mtime_ns, f1.stat().st_mtime_ns), mtimes_before)
        self.assertEqual(manifest_path.read_text(encoding="utf-8"), manifest_before)

    def test_09_detects_and_recovers_from_missing_or_corrupted_output(self) -> None:
        unrelated = self.out_dir.parent / "keep_me.txt"
        unrelated.parent.mkdir(parents=True, exist_ok=True)
        unrelated.write_text("unrelated", encoding="utf-8")

        run_ingestion(self.xlsx_path, self.out_dir, self.contract)
        f2 = self.out_dir / "year_2010_2011.jsonl.gz"
        f2_orig_hash = sha256_file(f2)

        # Missing output -> rebuild
        f2.unlink()
        rebuilt_missing = run_ingestion(self.xlsx_path, self.out_dir, self.contract)
        self.assertEqual(rebuilt_missing["action"], "EXTRACTED")
        self.assertEqual(sha256_file(f2), f2_orig_hash)

        # Corrupted output -> rebuild
        f2.write_bytes(b"corrupted-bytes")
        rebuilt_corrupt = run_ingestion(self.xlsx_path, self.out_dir, self.contract)
        self.assertEqual(rebuilt_corrupt["action"], "EXTRACTED")
        self.assertEqual(sha256_file(f2), f2_orig_hash)
        self.assertEqual(unrelated.read_text(encoding="utf-8"), "unrelated")

    def test_10_failure_safe_cleanup_leaves_no_partial_outputs(self) -> None:
        # First establish a valid extraction, then simulate a mid-run failure during rebuild
        run_ingestion(self.xlsx_path, self.out_dir, self.contract)
        manifest_path = self.out_dir / MANIFEST_FILENAME
        f1 = self.out_dir / "year_2009_2010.jsonl.gz"
        f1_hash_before = sha256_file(f1)

        # Trigger rebuild by removing manifest, then fail mid-extraction via hook
        manifest_path.unlink()

        def boom(sheet_name: str, _path: Path) -> None:
            if sheet_name == "Year 2010-2011":
                raise RuntimeError("simulated interruption")

        with self.assertRaises(RuntimeError):
            run_ingestion(self.xlsx_path, self.out_dir, self.contract, _post_sheet_hook=boom)

        # Existing committed file untouched, no manifest committed, no leftover temp dir
        self.assertEqual(sha256_file(f1), f1_hash_before)
        self.assertFalse(manifest_path.exists())
        leftovers = [p.name for p in self.out_dir.iterdir() if p.name.startswith(".tmp_ingest_")]
        self.assertEqual(leftovers, [])


if __name__ == "__main__":
    unittest.main()

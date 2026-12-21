"""Unit tests for analytics/load_online_retail_ii.py (all 17 required scenarios)."""

from __future__ import annotations

import gzip
import hashlib
import json
import sys
import tempfile
import unittest
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from unittest.mock import MagicMock

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from analytics.load_online_retail_ii import (
    EXPECTED_DB_NAME,
    LoaderError,
    build_batch_params,
    build_file_params,
    convert_invoice_date,
    convert_price,
    convert_quantity,
    convert_text_identifier,
    load_into_postgres,
    parse_and_convert_record,
    resolve_db_config,
    validate_manifest_and_sources,
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_gz_jsonl(path: Path, records: list[dict[str, object]]) -> tuple[int, str]:
    with gzip.open(path, "wt", encoding="utf-8") as fh:
        for r in records:
            fh.write(json.dumps(r) + "\n")
    return path.stat().st_size, _sha256(path)


def _sample_record(sheet: str, row_num: int, **overrides: object) -> dict[str, object]:
    rec: dict[str, object] = {
        "Invoice": 489434,
        "StockCode": "85048",
        "Description": " LIGHTS ",
        "Quantity": 12,
        "InvoiceDate": "2009-12-01T07:45:00",
        "Price": 6.95,
        "Customer ID": 13085,
        "Country": "United Kingdom",
        "_source_sheet": sheet,
        "_source_row_number": row_num,
    }
    rec.update(overrides)
    return rec


def _make_fixture(tmp: Path) -> tuple[Path, Path, str, dict[str, object]]:
    wb = tmp / "dummy.xlsx"
    wb.write_bytes(b"fake-xlsx-content")
    wb_sha = _sha256(wb)

    raw_dir = tmp / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    s1_path = raw_dir / "year_2009_2010.jsonl.gz"
    s2_path = raw_dir / "year_2010_2011.jsonl.gz"

    s1_sz, s1_sha = _write_gz_jsonl(s1_path, [_sample_record("Year 2009-2010", 2)])
    s2_sz, s2_sha = _write_gz_jsonl(s2_path, [_sample_record("Year 2010-2011", 2, StockCode="m", Price=0.001, **{"Customer ID": None})])

    manifest: dict[str, object] = {
        "source": {
            "filename": wb.name,
            "path": "data/raw/dummy.xlsx",
            "size_bytes": wb.stat().st_size,
            "sha256": wb_sha,
            "expected_total_rows": 2,
        },
        "extraction": {
            "script": "analytics/ingest_online_retail_ii.py",
            "ingestion_version": "1.0.0",
            "extracted_at_utc": "2026-12-20T03:22:02+00:00",
            "batch_id": "test_batch_001",
            "status": "SUCCEEDED",
            "output_format": "jsonl",
            "compression": "gzip",
            "deduplication_applied": False,
            "overlap_removed": False,
            "normalization_applied": False,
            "classification_applied": False,
        },
        "validation": {
            "source_integrity_passed": True,
            "header_validation_passed": True,
            "overall_reconciliation_passed": True,
            "total_extracted_rows": 2,
            "total_empty_physical_rows": 0,
            "sheets": [
                {
                    "sheet_name": "Year 2009-2010",
                    "output_filename": s1_path.name,
                    "output_path": "data/processed/raw/year_2009_2010.jsonl.gz",
                    "output_size_bytes": s1_sz,
                    "output_sha256": s1_sha,
                    "expected_rows": 1,
                    "extracted_rows": 1,
                    "empty_physical_rows": 0,
                    "first_source_row_number": 2,
                    "last_source_row_number": 2,
                    "header_validation_passed": True,
                    "reconciliation_passed": True,
                },
                {
                    "sheet_name": "Year 2010-2011",
                    "output_filename": s2_path.name,
                    "output_path": "data/processed/raw/year_2010_2011.jsonl.gz",
                    "output_size_bytes": s2_sz,
                    "output_sha256": s2_sha,
                    "expected_rows": 1,
                    "extracted_rows": 1,
                    "empty_physical_rows": 0,
                    "first_source_row_number": 2,
                    "last_source_row_number": 2,
                    "header_validation_passed": True,
                    "reconciliation_passed": True,
                },
            ],
        },
    }
    (raw_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return raw_dir, wb, wb_sha, manifest


class TestLoadOnlineRetailII(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.raw_dir, self.wb, self.wb_sha, self.manifest = _make_fixture(self.tmp)
        self.sheet_counts = {"Year 2009-2010": 1, "Year 2010-2011": 1}

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_01_manifest_fingerprint_validation(self) -> None:
        ok = validate_manifest_and_sources(self.raw_dir, self.wb, self.wb_sha, self.sheet_counts)
        self.assertEqual(ok["extraction"]["batch_id"], "test_batch_001")
        with self.assertRaises(LoaderError):
            validate_manifest_and_sources(self.raw_dir, self.wb, "0" * 64, self.sheet_counts)

    def test_02_file_checksum_mismatch_rejected(self) -> None:
        mf = json.loads((self.raw_dir / "manifest.json").read_text(encoding="utf-8"))
        mf["validation"]["sheets"][0]["output_sha256"] = "a" * 64
        (self.raw_dir / "manifest.json").write_text(json.dumps(mf), encoding="utf-8")
        with self.assertRaises(LoaderError):
            validate_manifest_and_sources(self.raw_dir, self.wb, self.wb_sha, self.sheet_counts)

    def test_03_invalid_json_detected(self) -> None:
        with self.assertRaises(LoaderError):
            parse_and_convert_record("{not-json", "Year 2009-2010", 1)

    def test_04_invalid_gzip_rejected(self) -> None:
        bad = self.raw_dir / "year_2009_2010.jsonl.gz"
        bad.write_bytes(b"not-gzip")
        mf = json.loads((self.raw_dir / "manifest.json").read_text(encoding="utf-8"))
        mf["validation"]["sheets"][0]["output_size_bytes"] = bad.stat().st_size
        mf["validation"]["sheets"][0]["output_sha256"] = _sha256(bad)
        (self.raw_dir / "manifest.json").write_text(json.dumps(mf), encoding="utf-8")
        with self.assertRaises(LoaderError):
            validate_manifest_and_sources(self.raw_dir, self.wb, self.wb_sha, self.sheet_counts)

    def test_05_missing_required_field_rejected(self) -> None:
        rec = _sample_record("Year 2009-2010", 2)
        del rec["Country"]
        with self.assertRaises(LoaderError):
            parse_and_convert_record(json.dumps(rec), "Year 2009-2010", 1)

    def test_06_provenance_validation(self) -> None:
        rec = _sample_record("Year 2010-2011", 2)
        with self.assertRaises(LoaderError):
            parse_and_convert_record(json.dumps(rec), "Year 2009-2010", 1)
        rec2 = _sample_record("Year 2009-2010", 1)  # row 1 is header
        with self.assertRaises(LoaderError):
            parse_and_convert_record(json.dumps(rec2), "Year 2009-2010", 1)

    def test_07_preserves_nulls_and_whitespace(self) -> None:
        rec = _sample_record("Year 2009-2010", 5, StockCode="47503J ", Description=" WHITE ", **{"Customer ID": None})
        parsed = parse_and_convert_record(json.dumps(rec), "Year 2009-2010", 1)
        self.assertEqual(parsed[3], "47503J ")
        self.assertEqual(parsed[4], " WHITE ")
        self.assertIsNone(parsed[8])

    def test_08_decimal_conversion_without_rounding(self) -> None:
        self.assertEqual(convert_price(Decimal("0.001")), Decimal("0.001"))
        self.assertEqual(convert_price(Decimal("-53594.36")), Decimal("-53594.36"))
        with self.assertRaises(LoaderError):
            convert_price(Decimal("0.0015"))  # finer than NUMERIC(14,3)
        with self.assertRaises(LoaderError):
            convert_price(0.001)  # binary float rejected

    def test_09_identifier_to_text_conversion(self) -> None:
        self.assertEqual(convert_text_identifier(13085, "Customer ID"), "13085")
        self.assertEqual(convert_text_identifier("m", "StockCode"), "m")
        self.assertIsNone(convert_text_identifier(None, "Customer ID"))

    def test_10_rejects_invalid_numeric_identifiers(self) -> None:
        with self.assertRaises(LoaderError):
            convert_text_identifier(13085.5, "Customer ID")
        with self.assertRaises(LoaderError):
            convert_text_identifier(Decimal("13085.2"), "Customer ID")
        with self.assertRaises(LoaderError):
            convert_text_identifier(True, "Invoice")
        with self.assertRaises(LoaderError):
            convert_quantity(12.5)

    def test_11_timestamp_validation(self) -> None:
        self.assertEqual(convert_invoice_date("2010-12-01T08:26:00"), datetime(2010, 12, 1, 8, 26))
        with self.assertRaises(LoaderError):
            convert_invoice_date("2010-12-01T08:26:00+00:00")  # tz-aware rejected
        with self.assertRaises(LoaderError):
            convert_invoice_date("not-a-date")

    def test_12_batch_and_file_metadata_mapping(self) -> None:
        bp = build_batch_params(self.manifest)
        self.assertEqual(bp[0], "test_batch_001")
        self.assertEqual(bp[12], "2026-12-20T03:22:02+00:00")
        self.assertEqual(bp[17:21], (False, False, False, False))
        fp = build_file_params("test_batch_001", self.manifest["validation"]["sheets"][0])
        self.assertEqual(fp[1], "Year 2009-2010")
        self.assertEqual(fp[7], 1)

    def test_13_idempotent_already_valid(self) -> None:
        cur = MagicMock()
        s0, s1 = self.manifest["validation"]["sheets"]
        cur.fetchone.side_effect = [
            (EXPECTED_DB_NAME,),
            ("test_batch_001", self.wb_sha, self.wb.stat().st_size, 2, 2, "SUCCEEDED", "LOADED", 2, True),
        ]
        cur.fetchall.side_effect = [
            [("Year 2009-2010", 1, 2, 2), ("Year 2010-2011", 1, 2, 2)],
            [
                ("Year 2009-2010", s0["output_sha256"], s0["output_size_bytes"], 1, 1),
                ("Year 2010-2011", s1["output_sha256"], s1["output_size_bytes"], 1, 1),
            ],
        ]
        conn = MagicMock()
        conn.cursor.return_value.__enter__.return_value = cur
        res = load_into_postgres(conn, self.raw_dir, self.manifest, reconcile=False)
        self.assertEqual(res["action"], "SKIPPED_ALREADY_VALID")
        conn.commit.assert_not_called()

    def test_14_incomplete_batch_fails_closed(self) -> None:
        cur = MagicMock()
        cur.fetchone.side_effect = [
            (EXPECTED_DB_NAME,),
            ("test_batch_001", self.wb_sha, self.wb.stat().st_size, 2, 2, "SUCCEEDED", "LOADING", None, True),
        ]
        cur.fetchall.side_effect = [[("Year 2009-2010", 1, 2, 2)], []]
        conn = MagicMock()
        conn.cursor.return_value.__enter__.return_value = cur
        with self.assertRaises(LoaderError) as ctx:
            load_into_postgres(conn, self.raw_dir, self.manifest, reconcile=False)
        self.assertIn("fail-closed", str(ctx.exception))

    def test_15_transaction_rollback_on_failure(self) -> None:
        cur = MagicMock()
        cur.fetchone.side_effect = [(EXPECTED_DB_NAME,), None]
        cur.copy_expert.side_effect = RuntimeError("simulated COPY failure")
        conn = MagicMock()
        conn.cursor.return_value.__enter__.return_value = cur
        with self.assertRaises(RuntimeError):
            load_into_postgres(conn, self.raw_dir, self.manifest, reconcile=False)
        conn.rollback.assert_called_once()
        conn.commit.assert_not_called()

    def test_16_rejects_non_dev_db_or_pooled_host(self) -> None:
        base = {
            "DBT_POSTGRES_HOST": "ep-dev.ap-southeast-1.aws.neon.tech",
            "DBT_POSTGRES_PORT": "5432",
            "DBT_POSTGRES_DB": "driftmedic_dev",
            "DBT_POSTGRES_USER": "u",
            "DBT_POSTGRES_PASSWORD": "p",
            "DBT_POSTGRES_SSLMODE": "require",
        }
        self.assertEqual(resolve_db_config(base, base["DBT_POSTGRES_HOST"]).dbname, "driftmedic_dev")
        with self.assertRaises(LoaderError):
            resolve_db_config({**base, "DBT_POSTGRES_DB": "neondb"})
        with self.assertRaises(LoaderError):
            resolve_db_config({**base, "DBT_POSTGRES_HOST": "ep-dev-pooler.ap-southeast-1.aws.neon.tech"})
        with self.assertRaises(LoaderError):
            resolve_db_config(base, "ep-other.ap-southeast-1.aws.neon.tech")

    def test_17_expected_record_count_reconciliation(self) -> None:
        with self.assertRaises(LoaderError):
            validate_manifest_and_sources(self.raw_dir, self.wb, self.wb_sha, {"Year 2009-2010": 99, "Year 2010-2011": 1})


if __name__ == "__main__":
    unittest.main()

"""Unit tests for analytics/dbt/generate_classification_seeds.py."""

from __future__ import annotations

import csv
import hashlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from analytics.dbt.generate_classification_seeds import (
    ALLOWED_TOP_LEVEL_CLASSES,
    DEFAULT_SEEDS_DIR,
    DEFAULT_YAML_PATH,
    EXCEPTIONS_FILENAME,
    META_FILENAME,
    RULES_FILENAME,
    build_seed_contents,
    generate_seeds,
)


class TestGenerateClassificationSeeds(unittest.TestCase):
    def test_01_committed_seeds_match_yaml_with_no_drift(self) -> None:
        ok, messages = generate_seeds(DEFAULT_YAML_PATH, DEFAULT_SEEDS_DIR, check_only=True)
        self.assertTrue(ok, f"Seed drift detected: {messages}")
        self.assertEqual(messages, [])

    def test_02_generation_is_byte_for_byte_deterministic(self) -> None:
        first = build_seed_contents(DEFAULT_YAML_PATH)
        second = build_seed_contents(DEFAULT_YAML_PATH)
        self.assertEqual(first, second)

    def test_03_all_rules_use_only_seven_approved_classes_and_include_hidden_overrides(self) -> None:
        contents = build_seed_contents(DEFAULT_YAML_PATH)
        rows = list(csv.DictReader(io.StringIO(contents[RULES_FILENAME])))
        self.assertEqual(len(rows), 21)  # 7 accounting + 7 non-merch exact + 2 non-merch prefix + 4 unresolved exact + 1 unresolved prefix

        used_classes = {r["record_class"] for r in rows}
        self.assertTrue(used_classes.issubset(ALLOWED_TOP_LEVEL_CLASSES))

        by_key = {(r["match_type"], r["match_value"]): r for r in rows}
        # Hidden 5-digit overrides
        self.assertEqual(by_key[("EXACT", "23444")]["record_class"], "NON_MERCHANDISE_FEE")
        self.assertEqual(by_key[("EXACT", "22016")]["record_class"], "NON_MERCHANDISE_FEE")
        # Accounting & manual
        self.assertEqual(by_key[("EXACT", "M")]["record_class"], "ACCOUNTING_ADJUSTMENT")
        self.assertEqual(by_key[("EXACT", "B")]["record_class"], "ACCOUNTING_ADJUSTMENT")
        # Prefix rules
        self.assertEqual(by_key[("PREFIX", "GIFT_0001_")]["record_class"], "NON_MERCHANDISE_FEE")
        self.assertEqual(by_key[("PREFIX", "TEST")]["record_class"], "NON_MERCHANDISE_FEE")
        self.assertEqual(by_key[("PREFIX", "DCGS")]["status"], "UNRESOLVED")
        # Unresolved & unknown codes
        for code in ("PADS", "SP1002"):
            self.assertEqual(by_key[("EXACT", code)]["status"], "UNRESOLVED")
        for code in ("C3", "GIFT"):
            self.assertEqual(by_key[("EXACT", code)]["status"], "UNKNOWN")

    def test_04_covers_all_61_non_standard_codes_if_catalogue_present(self) -> None:
        catalogue = REPO_ROOT / "analytics" / "profiling" / "outputs" / "stockcode_catalogue.csv"
        if not catalogue.is_file():
            self.skipTest("Local gitignored stockcode_catalogue.csv not present")

        contents = build_seed_contents(DEFAULT_YAML_PATH)
        rows = list(csv.DictReader(io.StringIO(contents[RULES_FILENAME])))
        exact = {r["match_value"] for r in rows if r["match_type"] == "EXACT"}
        prefixes = tuple(r["match_value"] for r in rows if r["match_type"] == "PREFIX")

        with catalogue.open("r", encoding="utf-8", newline="") as fh:
            non_std = [r["stock_norm"] for r in csv.DictReader(fh) if r["pattern"] == "NON_STANDARD"]
        self.assertEqual(len(non_std), 61)
        uncovered = [c for c in non_std if c not in exact and not c.startswith(prefixes)]
        self.assertEqual(uncovered, [])

    def test_05_exceptions_and_meta_sha256_match_yaml(self) -> None:
        contents = build_seed_contents(DEFAULT_YAML_PATH)
        exc_rows = list(csv.DictReader(io.StringIO(contents[EXCEPTIONS_FILENAME])))
        exc_invs = {r["invoice"] for r in exc_rows}
        self.assertEqual(exc_invs, {"C496350", "C556445"})

        meta_rows = {r["meta_key"]: r["meta_value"] for r in csv.DictReader(io.StringIO(contents[META_FILENAME]))}
        expected_sha = hashlib.sha256(DEFAULT_YAML_PATH.read_bytes()).hexdigest()
        self.assertEqual(meta_rows["yaml_sha256"], expected_sha)
        self.assertEqual(meta_rows["total_rules"], "21")

    def test_06_check_mode_detects_missing_and_drifted_seed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            seeds_dir = Path(tmp)
            ok, msgs = generate_seeds(DEFAULT_YAML_PATH, seeds_dir, check_only=True)
            self.assertFalse(ok)
            self.assertEqual(len(msgs), 3)

            generate_seeds(DEFAULT_YAML_PATH, seeds_dir, check_only=False)
            ok, msgs = generate_seeds(DEFAULT_YAML_PATH, seeds_dir, check_only=True)
            self.assertTrue(ok)

            # Tamper one seed
            rules_file = seeds_dir / RULES_FILENAME
            rules_file.write_text(rules_file.read_text(encoding="utf-8") + "tamper\n", encoding="utf-8")
            ok, msgs = generate_seeds(DEFAULT_YAML_PATH, seeds_dir, check_only=True)
            self.assertFalse(ok)
            self.assertEqual(msgs, [f"DRIFTED: {RULES_FILENAME}"])

    def test_07_rejects_overlapping_prefix_and_invalid_class(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad_yaml = Path(tmp) / "bad.yaml"
            base_text = DEFAULT_YAML_PATH.read_text(encoding="utf-8")
            bad_yaml.write_text(base_text.replace('record_class: "ACCOUNTING_ADJUSTMENT"', 'record_class: "BOGUS_CLASS"', 1), encoding="utf-8")
            with self.assertRaises(ValueError):
                build_seed_contents(bad_yaml)

            overlap_yaml = Path(tmp) / "overlap.yaml"
            overlap_yaml.write_text(
                base_text.replace(
                    '- prefix: "TEST"',
                    '- prefix: "DCGS00"\n      status: "CONFIRMED"\n      record_class: "NON_MERCHANDISE_FEE"\n      subtype: "TEST_PRODUCT"\n    - prefix: "TEST"',
                ),
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                build_seed_contents(overlap_yaml)


if __name__ == "__main__":
    unittest.main()

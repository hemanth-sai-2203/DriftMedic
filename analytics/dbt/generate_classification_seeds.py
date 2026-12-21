"""Deterministically generate dbt seed CSVs from analytics/config/stockcode_classification.yaml.

The YAML file remains the single source of truth. Run with --check in CI or locally
to detect drift between the YAML configuration and the generated dbt seed files.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import sys
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_YAML_PATH = REPO_ROOT / "analytics" / "config" / "stockcode_classification.yaml"
DEFAULT_SEEDS_DIR = Path(__file__).resolve().parent / "seeds"

ALLOWED_TOP_LEVEL_CLASSES = frozenset(
    {
        "VALID_SALE",
        "CANCELLATION_RETURN",
        "NON_MERCHANDISE_FEE",
        "ACCOUNTING_ADJUSTMENT",
        "INVENTORY_ADJUSTMENT",
        "ZERO_PRICE_LINE",
        "ANOMALOUS_RECORD",
    }
)
ALLOWED_STATUSES = frozenset({"CONFIRMED", "UNRESOLVED", "UNKNOWN"})

RULES_FILENAME = "stockcode_classification_rules.csv"
EXCEPTIONS_FILENAME = "stockcode_invoice_exceptions.csv"
META_FILENAME = "stockcode_classification_meta.csv"

RULES_HEADERS = [
    "rule_id",
    "match_type",
    "match_value",
    "rule_group",
    "rule_priority",
    "status",
    "record_class",
    "subtype",
]
EXCEPTIONS_HEADERS = [
    "invoice",
    "paired_context_invoice",
    "stock_code",
    "record_class",
    "subtype",
    "flag_name",
    "rationale",
]
META_HEADERS = ["meta_key", "meta_value"]


def _validate_class_and_status(record_class: str, status: str, label: str) -> None:
    if record_class not in ALLOWED_TOP_LEVEL_CLASSES:
        raise ValueError(f"Invalid top-level record_class {record_class!r} for {label}.")
    if status not in ALLOWED_STATUSES:
        raise ValueError(f"Invalid status {status!r} for {label}.")


def _render_csv(headers: list[str], rows: list[dict[str, Any]]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=headers, lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({h: "" if row.get(h) is None else row.get(h) for h in headers})
    return buf.getvalue()


def build_seed_contents(yaml_path: Path = DEFAULT_YAML_PATH) -> dict[str, str]:
    """Parse, validate, and render deterministic seed CSV contents from YAML."""
    raw_bytes = yaml_path.read_bytes()
    yaml_sha256 = hashlib.sha256(raw_bytes).hexdigest()
    cfg = yaml.safe_load(raw_bytes.decode("utf-8"))
    if not isinstance(cfg, dict):
        raise ValueError(f"Expected YAML mapping in {yaml_path}.")

    rules: list[dict[str, Any]] = []
    exact_seen: dict[str, str] = {}
    prefix_seen: dict[str, str] = {}

    def add_rule(
        match_type: str,
        raw_value: str,
        rule_group: str,
        priority: int,
        status: str,
        record_class: str,
        subtype: str,
    ) -> None:
        norm_value = str(raw_value).strip().upper()
        if not norm_value:
            raise ValueError(f"Empty match value in {rule_group}.")
        _validate_class_and_status(record_class, status, f"{rule_group}:{norm_value}")

        if match_type == "EXACT":
            if norm_value in exact_seen:
                raise ValueError(
                    f"Duplicate EXACT rule for {norm_value!r} "
                    f"({exact_seen[norm_value]} vs {rule_group})."
                )
            exact_seen[norm_value] = rule_group
        elif match_type == "PREFIX":
            if norm_value in prefix_seen:
                raise ValueError(
                    f"Duplicate PREFIX rule for {norm_value!r} "
                    f"({prefix_seen[norm_value]} vs {rule_group})."
                )
            prefix_seen[norm_value] = rule_group
        else:
            raise ValueError(f"Unsupported match_type: {match_type!r}")

        slug = norm_value.lower().replace(" ", "_")
        rule_id = f"{rule_group.lower()}__{match_type.lower()}__{slug}"
        rules.append(
            {
                "rule_id": rule_id,
                "match_type": match_type,
                "match_value": norm_value,
                "rule_group": rule_group,
                "rule_priority": priority,
                "status": status,
                "record_class": record_class,
                "subtype": subtype,
            }
        )

    # Step 2: confirmed_accounting
    for item in cfg.get("confirmed_accounting", []):
        add_rule(
            "EXACT",
            item["code"],
            "CONFIRMED_ACCOUNTING",
            20,
            item["status"],
            item["record_class"],
            item["subtype"],
        )

    # Step 3: confirmed_non_merchandise
    nonm = cfg.get("confirmed_non_merchandise", {})
    for item in nonm.get("exact_codes", []):
        add_rule(
            "EXACT",
            item["code"],
            "CONFIRMED_NON_MERCHANDISE",
            30,
            item["status"],
            item["record_class"],
            item["subtype"],
        )
    for item in nonm.get("prefix_rules", []):
        add_rule(
            "PREFIX",
            item["prefix"],
            "CONFIRMED_NON_MERCHANDISE",
            30,
            item["status"],
            item["record_class"],
            item["subtype"],
        )

    # Step 5: unresolved_codes (never added to confirmed merchandise)
    unres = cfg.get("unresolved_codes", {})
    for item in unres.get("exact_codes", []):
        add_rule(
            "EXACT",
            item["code"],
            "UNRESOLVED_CODE",
            50,
            item["status"],
            item["default_record_class"],
            item["subtype"],
        )
    for item in unres.get("prefix_rules", []):
        add_rule(
            "PREFIX",
            item["prefix"],
            "UNRESOLVED_CODE",
            50,
            item["status"],
            item["default_record_class"],
            item["subtype"],
        )

    # Verify zero overlapping prefixes and zero exact-vs-prefix ambiguity
    prefixes = sorted(prefix_seen.keys())
    for i, p1 in enumerate(prefixes):
        for p2 in prefixes[i + 1 :]:
            if p1.startswith(p2) or p2.startswith(p1):
                raise ValueError(f"Overlapping PREFIX rules detected: {p1!r} vs {p2!r}")
    for code in sorted(exact_seen.keys()):
        for pref in prefixes:
            if code.startswith(pref):
                raise ValueError(f"EXACT rule {code!r} overlaps PREFIX rule {pref!r}")

    rules.sort(key=lambda r: (r["rule_priority"], r["match_type"], r["match_value"]))

    # Documented invoice exceptions
    exceptions: list[dict[str, Any]] = []
    exc_seen: set[str] = set()
    for item in cfg.get("documented_invoice_exceptions", []):
        inv = str(item["invoice"]).strip().upper()
        if inv in exc_seen:
            raise ValueError(f"Duplicate invoice exception: {inv!r}")
        exc_seen.add(inv)
        _validate_class_and_status(item["record_class"], "CONFIRMED", f"exception:{inv}")
        flags = item.get("flags", [])
        if len(flags) != 1:
            raise ValueError(f"Expected exactly 1 primary flag on exception {inv!r}, got {flags!r}")
        exceptions.append(
            {
                "invoice": inv,
                "paired_context_invoice": str(item.get("paired_context_invoice") or "").strip().upper(),
                "stock_code": str(item["stock_code"]).strip().upper(),
                "record_class": item["record_class"],
                "subtype": item["subtype"],
                "flag_name": flags[0],
                "rationale": item["rationale"],
            }
        )
    exceptions.sort(key=lambda r: r["invoice"])

    # Meta seed (single key/value table tying seeds back to exact YAML digest)
    merch_pat = cfg["confirmed_merchandise_pattern"]
    fallback = cfg["unknown_stockcode_fallback"]
    _validate_class_and_status(fallback["default_record_class"], fallback["status"], "unknown_fallback")

    meta_rows = [
        {"meta_key": "merchandise_regex", "meta_value": merch_pat["regex"]},
        {"meta_key": "source_sha256", "meta_value": cfg["source_sha256"]},
        {"meta_key": "stock_code_rule", "meta_value": cfg["normalization"]["stock_code_rule"]},
        {"meta_key": "total_exact_rules", "meta_value": str(len(exact_seen))},
        {"meta_key": "total_prefix_rules", "meta_value": str(len(prefix_seen))},
        {"meta_key": "total_rules", "meta_value": str(len(rules))},
        {"meta_key": "unknown_default_class", "meta_value": fallback["default_record_class"]},
        {"meta_key": "unknown_default_subtype", "meta_value": fallback["subtype"]},
        {"meta_key": "yaml_sha256", "meta_value": yaml_sha256},
        {"meta_key": "yaml_version", "meta_value": str(cfg["version"])},
    ]

    return {
        RULES_FILENAME: _render_csv(RULES_HEADERS, rules),
        EXCEPTIONS_FILENAME: _render_csv(EXCEPTIONS_HEADERS, exceptions),
        META_FILENAME: _render_csv(META_HEADERS, meta_rows),
    }


def generate_seeds(
    yaml_path: Path = DEFAULT_YAML_PATH,
    seeds_dir: Path = DEFAULT_SEEDS_DIR,
    check_only: bool = False,
) -> tuple[bool, list[str]]:
    contents = build_seed_contents(yaml_path)
    if check_only:
        drifted: list[str] = []
        for fname, expected in contents.items():
            fpath = seeds_dir / fname
            if not fpath.is_file():
                drifted.append(f"MISSING: {fname}")
            elif fpath.read_text(encoding="utf-8") != expected:
                drifted.append(f"DRIFTED: {fname}")
        return (len(drifted) == 0), drifted

    seeds_dir.mkdir(parents=True, exist_ok=True)
    written: list[str] = []
    for fname, body in contents.items():
        fpath = seeds_dir / fname
        fpath.write_text(body, encoding="utf-8", newline="\n")
        written.append(fname)
    return True, written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Generate deterministic dbt classification seed CSVs from YAML config."
    )
    parser.add_argument("--yaml", type=Path, default=DEFAULT_YAML_PATH, help="Source YAML config path")
    parser.add_argument("--seeds-dir", type=Path, default=DEFAULT_SEEDS_DIR, help="Output dbt seeds dir")
    parser.add_argument("--check", action="store_true", help="Fail non-zero if seeds drift from YAML")
    args = parser.parse_args(argv)

    ok, messages = generate_seeds(args.yaml, args.seeds_dir, check_only=args.check)
    if not ok:
        for msg in messages:
            print(msg, file=sys.stderr)
        return 1
    action = "CHECK_PASSED" if args.check else "GENERATED"
    print(f"{action}: {', '.join(messages) if messages else 'no drift'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

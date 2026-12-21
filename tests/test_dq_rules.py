"""Unit tests for deterministic DQ rules and checksummed evidence artifacts."""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from analytics.dq_engine.models import DQStatus, VALID_DQ_GROUP_IDS
from analytics.dq_engine.rules import evaluate_all_rules
from analytics.fault_injection.isolation import sha256_file


def test_rules_emit_checksummed_evidence_for_large_violations(tmp_path: Path) -> None:
    rows = [{"source_row_number": i, "field": "Price", "value": "TBD"} for i in range(75)]
    facts = {
        "mode": "artifact",
        "type_drift": {"price_parse_errors": 75, "quantity_non_integral": 0},
        "_evidence_rows": {"price_parse_errors": rows, "quantity_non_integral": []},
    }
    results, ev_artifacts = evaluate_all_rules(facts=facts, evidence_dir=tmp_path / "ev")
    price_rule = next(r for r in results if r.rule_id == "DQ_G5_PRICE_NUMERIC_PARSEABLE")
    qty_rule = next(r for r in results if r.rule_id == "DQ_G4_QUANTITY_INTEGRAL")

    assert price_rule.status == DQStatus.FAIL
    assert price_rule.evidence["stored_separately"] is True
    assert price_rule.evidence["count"] == 75
    assert qty_rule.status == DQStatus.PASS
    assert len(ev_artifacts) == 1
    ev_path = Path(ev_artifacts[0]["path"])
    assert ev_path.is_file()
    assert sha256_file(ev_path) == ev_artifacts[0]["sha256"]


def test_rules_pass_when_schema_and_batch_contracts_hold(tmp_path: Path) -> None:
    facts = {
        "mode": "artifact",
        "simulated_batch_metadata": {
            "target_date": "2011-10-12",
            "is_expected_trading_day": True,
            "expected_batch_count": 1,
            "available_batch_count": 1,
            "day_activity_status": "ACTIVE_TRADING_DAY",
        },
        "schema_contract_diff": {
            "before_headers": ["Invoice", "Price"],
            "after_headers": ["Invoice", "Price"],
            "missing_expected_headers": [],
            "unexpected_headers": [],
            "header_validation_passed": True,
        },
    }
    results, _ = evaluate_all_rules(facts=facts, evidence_dir=tmp_path / "ev")
    by_id = {r.rule_id: r for r in results}
    assert by_id["DQ_G8_EXPECTED_BATCH_PRESENT"].status == DQStatus.PASS
    assert by_id["DQ_G7_SOURCE_SCHEMA_CONTRACT"].status == DQStatus.PASS
    assert by_id["DQ_G9_SIMULATED_INGESTION_SLA"].status == DQStatus.DEFERRED


def test_rule_to_group_primary_mappings_and_validity(tmp_path: Path) -> None:
    """Regression test asserting primary metric-group taxonomy for audited rules."""
    facts = {
        "mode": "artifact",
        "batch_provenance_registry": {"distinct_batch_ids_sharing_sha256": 2},
        "replay_exact_duplicates": 2179,
        "leaked_unknown_stockcodes": 10,
        "precedence_regression": {"affected_count": 3393},
        "type_drift": {"price_parse_errors": 25, "quantity_non_integral": 25},
        "event_date_shift": {"row_count": 2179, "mismatch_count": 2179},
        "_evidence_rows": {},
    }
    results, _ = evaluate_all_rules(facts=facts, evidence_dir=tmp_path / "ev")
    by_id = {r.rule_id: r for r in results}

    # Every registered rule has a unique ID and a valid approved primary metric group.
    assert len(by_id) == len(results)
    for r in results:
        assert r.metric_group in VALID_DQ_GROUP_IDS

    # F03 batch-replay identity belongs primarily to Group 8.
    assert by_id["DQ_G8_NO_DUPLICATE_BATCH_SHA256"].metric_group == "GROUP_8_VOLUME_AND_MISSING_BATCH"
    assert by_id["DQ_G8_NO_DUPLICATE_BATCH_SHA256"].status == DQStatus.FAIL

    # F07 unknown StockCode leakage belongs primarily to Group 7.
    assert by_id["DQ_G7_NO_UNKNOWN_STOCKCODE_IN_VALID_SALE"].metric_group == "GROUP_7_SCHEMA_AND_INVOICE_CONSISTENCY"
    assert by_id["DQ_G7_NO_UNKNOWN_STOCKCODE_IN_VALID_SALE"].status == DQStatus.FAIL

    # F13 classification precedence belongs primarily to Group 7.
    assert by_id["DQ_G7_WRITEOFF_PRECEDENCE"].metric_group == "GROUP_7_SCHEMA_AND_INVOICE_CONSISTENCY"
    assert by_id["DQ_G7_WRITEOFF_PRECEDENCE"].status == DQStatus.FAIL

    # Group 4 remains responsible for quantity validity; Group 6 for date validity.
    assert by_id["DQ_G4_QUANTITY_INTEGRAL"].metric_group == "GROUP_4_INVALID_QUANTITY"
    assert by_id["DQ_G6_EVENT_DATE_MATCHES_RAW"].metric_group == "GROUP_6_INVALID_DATE_AND_ID_FORMATS"

    # Group 9 remains DEFERRED when explicit ingestion arrival metadata is absent.
    assert by_id["DQ_G9_SIMULATED_INGESTION_SLA"].metric_group == "GROUP_9_SIMULATED_FRESHNESS"
    assert by_id["DQ_G9_SIMULATED_INGESTION_SLA"].status == DQStatus.DEFERRED

"""Deterministic DQ rule registry evaluating observed metrics and facts only.

Two rule classes:
  - Contract / invariant rules (exact structural, type, reconciliation, SLA rules).
  - Clean-baseline comparison rules (for scope-comparable data).

Zero ground-truth leakage: no rule ever reads scenario_id or expected outcomes.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from analytics.dq_engine.evidence import store_evidence_rows
from analytics.dq_engine.models import DQStatus, RuleResult, Severity
from analytics.fault_injection.catalogue import canonical_sha256

RULESET_VERSION = "1.0.0"


def ruleset_fingerprint() -> str:
    """Return stable fingerprint identifying the deterministic ruleset version."""
    return canonical_sha256(
        {
            "ruleset_version": RULESET_VERSION,
            "groups": 9,
            "policy": "contract_invariants_plus_scope_comparable_baseline",
        }
    )


def evaluate_all_rules(
    *,
    facts: dict[str, Any],
    evidence_dir: Path,
) -> tuple[list[RuleResult], list[dict[str, Any]]]:
    """Execute deterministic DQ rules purely against observed *facts*."""
    results: list[RuleResult] = []
    evidence_artifacts: list[dict[str, Any]] = []

    if facts.get("mode") == "baseline":
        results.extend(_evaluate_baseline_rules(facts["baseline_metrics"], facts["reconciliation_residual"]))
        return results, evidence_artifacts

    ev_rows_map: dict[str, list[dict[str, Any]]] = facts.get("_evidence_rows", {})

    def attach_ev(key: str) -> dict[str, Any]:
        rows = ev_rows_map.get(key)
        if not rows:
            return {}
        ref, art = store_evidence_rows(name=key, rows=rows, evidence_dir=evidence_dir)
        if art is not None:
            evidence_artifacts.append(art)
        return ref

    if "simulated_batch_metadata" in facts:
        m = facts["simulated_batch_metadata"]
        avail = m.get("available_batch_count", 0)
        exp = m.get("expected_batch_count", 1)
        is_exp_day = bool(m.get("is_expected_trading_day"))
        failed = is_exp_day and avail < exp
        results.append(
            RuleResult(
                rule_id="DQ_G8_EXPECTED_BATCH_PRESENT",
                metric_group="GROUP_8_VOLUME_AND_MISSING_BATCH",
                rule_name="Expected trading-day batch must be available",
                status=DQStatus.FAIL if failed else DQStatus.PASS,
                observed_value=avail,
                expected_value=exp,
                comparison_operator=">=",
                severity=Severity.HIGH,
                evidence={"target_date": m.get("target_date"), "day_activity_status": m.get("day_activity_status")},
                explanation=f"Expected trading day {m.get('target_date')} has {avail}/{exp} available batches.",
            )
        )

    if "precommit_integrity" in facts:
        rec = facts["precommit_integrity"]
        chk_ok = bool(rec.get("checksum_match"))
        cnt_ok = bool(rec.get("row_count_match"))
        results.append(
            RuleResult(
                rule_id="DQ_G8_FILE_CHECKSUM_AND_COUNT",
                metric_group="GROUP_8_VOLUME_AND_MISSING_BATCH",
                rule_name="Source file checksum and row count must match manifest",
                status=DQStatus.PASS if (chk_ok and cnt_ok) else DQStatus.FAIL,
                observed_value=rec.get("independently_verified_rows", rec.get("actual_rows")),
                expected_value=rec.get("declared_expected_rows"),
                comparison_operator="==",
                severity=Severity.CRITICAL,
                evidence={
                    "checksum_match": chk_ok,
                    "row_count_match": cnt_ok,
                    "declared_sha256": rec.get("declared_output_sha256"),
                    "actual_sha256": rec.get("independently_verified_sha256", rec.get("actual_output_sha256")),
                },
                explanation="Observed source file checksum/row count must reconcile with declared manifest.",
            )
        )

    if "batch_provenance_registry" in facts:
        reg = facts["batch_provenance_registry"]
        dup_batches = int(reg.get("distinct_batch_ids_sharing_sha256", 0))
        results.append(
            RuleResult(
                rule_id="DQ_G8_NO_DUPLICATE_BATCH_SHA256",
                metric_group="GROUP_8_VOLUME_AND_MISSING_BATCH",
                rule_name="Distinct batch IDs must not replay identical source SHA-256",
                status=DQStatus.FAIL if dup_batches > 1 else DQStatus.PASS,
                observed_value=dup_batches,
                expected_value=1,
                comparison_operator="<=",
                severity=Severity.MEDIUM,
                evidence={
                    "distinct_batch_ids_sharing_sha256": dup_batches,
                    "replay_exact_duplicates": facts.get("replay_exact_duplicates"),
                },
                explanation="Detected identical source content fingerprint registered across multiple batch IDs (secondary Group 2 duplicate-record observation preserved).",
            )
        )

    if "schema_contract_diff" in facts:
        diff = facts["schema_contract_diff"]
        missing = diff.get("missing_expected_headers", [])
        unexpected = diff.get("unexpected_headers", [])
        ok = len(missing) == 0 and len(unexpected) == 0 and bool(diff.get("header_validation_passed"))
        results.append(
            RuleResult(
                rule_id="DQ_G7_SOURCE_SCHEMA_CONTRACT",
                metric_group="GROUP_7_SCHEMA_AND_INVOICE_CONSISTENCY",
                rule_name="Source headers must match approved 8-column contract",
                status=DQStatus.PASS if ok else DQStatus.FAIL,
                observed_value=diff.get("after_headers"),
                expected_value=diff.get("before_headers"),
                comparison_operator="==",
                severity=Severity.CRITICAL,
                evidence={"missing_expected_headers": missing, "unexpected_headers": unexpected},
                explanation="Observed source headers deviate from the contracted 8-column schema.",
            )
        )

    if "type_drift" in facts:
        td = facts["type_drift"]
        results.append(
            RuleResult(
                rule_id="DQ_G5_PRICE_NUMERIC_PARSEABLE",
                metric_group="GROUP_5_INVALID_PRICE",
                rule_name="Price values must parse as exact NUMERIC(14,3)",
                status=DQStatus.FAIL if td["price_parse_errors"] > 0 else DQStatus.PASS,
                observed_value=td["price_parse_errors"],
                expected_value=0,
                comparison_operator="==",
                severity=Severity.HIGH,
                evidence=attach_ev("price_parse_errors"),
                explanation="Non-numeric Price strings detected; zero silent coercion allowed.",
            )
        )
        results.append(
            RuleResult(
                rule_id="DQ_G4_QUANTITY_INTEGRAL",
                metric_group="GROUP_4_INVALID_QUANTITY",
                rule_name="Quantity values must parse as exact integers",
                status=DQStatus.FAIL if td["quantity_non_integral"] > 0 else DQStatus.PASS,
                observed_value=td["quantity_non_integral"],
                expected_value=0,
                comparison_operator="==",
                severity=Severity.HIGH,
                evidence=attach_ev("quantity_non_integral"),
                explanation="Non-integral Quantity values detected; truncation forbidden.",
            )
        )

    if "mutated_customer_id_nulls" in facts:
        mc = facts["mutated_customer_id_nulls"]
        nulls = mc["null_count"]
        results.append(
            RuleResult(
                rule_id="DQ_G1_CUSTOMER_ID_COMPLETENESS_REGRESSION",
                metric_group="GROUP_1_COLUMN_NULL_RATES",
                rule_name="No unexpected NULL regression in previously populated Customer ID slice",
                status=DQStatus.FAIL if nulls > 0 else DQStatus.PASS,
                observed_value=nulls,
                expected_value=0,
                comparison_operator="==",
                severity=Severity.MEDIUM,
                evidence=attach_ev("customer_id_null_regression"),
                explanation="Unexpected NULL Customer ID values found inside an evaluated populated slice.",
            )
        )

    if "leaked_unknown_stockcodes" in facts:
        cnt = facts["leaked_unknown_stockcodes"]
        results.append(
            RuleResult(
                rule_id="DQ_G7_NO_UNKNOWN_STOCKCODE_IN_VALID_SALE",
                metric_group="GROUP_7_SCHEMA_AND_INVOICE_CONSISTENCY",
                rule_name="UNKNOWN/UNRESOLVED StockCodes must not enter VALID_SALE",
                status=DQStatus.FAIL if cnt > 0 else DQStatus.PASS,
                observed_value=cnt,
                expected_value=0,
                comparison_operator="==",
                severity=Severity.HIGH,
                evidence=attach_ev("leaked_unknown_stockcodes"),
                explanation="Unrecognised StockCode rows bypassed classification quarantine into VALID_SALE (secondary Group 6 identifier observation preserved).",
            )
        )

    if "price_scale_drift" in facts:
        ps = facts["price_scale_drift"]
        cnt = ps["changed_price_count"]
        results.append(
            RuleResult(
                rule_id="DQ_G5_UNIT_PRICE_SOURCE_MATCH",
                metric_group="GROUP_5_INVALID_PRICE",
                rule_name="Transformed unit prices must match raw source prices",
                status=DQStatus.FAIL if cnt > 0 else DQStatus.PASS,
                observed_value=cnt,
                expected_value=0,
                comparison_operator="==",
                severity=Severity.CRITICAL,
                evidence=attach_ev("price_scale_drift"),
                explanation="Observed unit prices diverge from raw source prices.",
            )
        )

    if "compensating_qty_price" in facts:
        cq = facts["compensating_qty_price"]
        failed = cq["qty_changed_count"] > 0 or cq["price_changed_count"] > 0
        results.append(
            RuleResult(
                rule_id="DQ_G4_G5_NO_COMPENSATING_QTY_PRICE_DRIFT",
                metric_group="GROUP_4_INVALID_QUANTITY",
                rule_name="Line quantity and unit price must match raw source even if revenue is invariant",
                status=DQStatus.FAIL if failed else DQStatus.PASS,
                observed_value={"qty_changed": cq["qty_changed_count"], "price_changed": cq["price_changed_count"]},
                expected_value={"qty_changed": 0, "price_changed": 0},
                comparison_operator="==",
                severity=Severity.HIGH,
                evidence={
                    "original_gross_sales": cq["original_gross_sales"],
                    "observed_gross_sales": cq["observed_gross_sales"],
                    "revenue_invariant": cq["revenue_invariant"],
                    "rows": attach_ev("compensating_qty_price"),
                },
                explanation="Detected quantity/price mismatches against raw source despite unchanged revenue total.",
            )
        )

    if "join_fanout" in facts:
        jf = facts["join_fanout"]
        extra = jf["extra_rows"]
        results.append(
            RuleResult(
                rule_id="DQ_G8_NO_JOIN_FANOUT",
                metric_group="GROUP_8_VOLUME_AND_MISSING_BATCH",
                rule_name="Intermediate output must not multiply source lines",
                status=DQStatus.FAIL if extra > 0 else DQStatus.PASS,
                observed_value=jf["output_rows"],
                expected_value=jf["unique_source_rows"],
                comparison_operator="==",
                severity=Severity.CRITICAL,
                evidence=jf,
                explanation="Intermediate join produced more lines than unique source records.",
            )
        )

    if "over_filtering" in facts:
        of = facts["over_filtering"]
        dropped = int(of.get("dropped_rows", 0))
        results.append(
            RuleResult(
                rule_id="DQ_G8_NO_UNINTENDED_ROW_LOSS",
                metric_group="GROUP_8_VOLUME_AND_MISSING_BATCH",
                rule_name="Intermediate VALID_SALE count must reconcile with canonical staging",
                status=DQStatus.FAIL if dropped > 0 else DQStatus.PASS,
                observed_value=of.get("retained_rows"),
                expected_value=of.get("canonical_valid_sale_total"),
                comparison_operator="==",
                severity=Severity.HIGH,
                evidence={"dropped_rows": dropped},
                explanation="Intermediate transformation dropped legitimate canonical VALID_SALE lines.",
            )
        )

    if "event_date_shift" in facts:
        ed = facts["event_date_shift"]
        cnt = ed["mismatch_count"]
        results.append(
            RuleResult(
                rule_id="DQ_G6_EVENT_DATE_MATCHES_RAW",
                metric_group="GROUP_6_INVALID_DATE_AND_ID_FORMATS",
                rule_name="Staging event_date must match raw InvoiceDate::date",
                status=DQStatus.FAIL if cnt > 0 else DQStatus.PASS,
                observed_value=cnt,
                expected_value=0,
                comparison_operator="==",
                severity=Severity.HIGH,
                evidence=attach_ev("event_date_shift"),
                explanation="Staging event_date diverges from raw naive InvoiceDate date.",
            )
        )

    if "precedence_regression" in facts:
        pr = facts["precedence_regression"]
        cnt = pr["affected_count"]
        results.append(
            RuleResult(
                rule_id="DQ_G7_WRITEOFF_PRECEDENCE",
                metric_group="GROUP_7_SCHEMA_AND_INVOICE_CONSISTENCY",
                rule_name="Non-C negative-qty zero-price write-offs must remain INVENTORY_ADJUSTMENT",
                status=DQStatus.FAIL if cnt > 0 else DQStatus.PASS,
                observed_value=cnt,
                expected_value=0,
                comparison_operator="==",
                severity=Severity.MEDIUM,
                evidence=attach_ev("precedence_regression"),
                explanation="Non-C negative-quantity zero-price records were misclassified as ZERO_PRICE_LINE (classification-consistency contract; secondary Group 4 observation preserved).",
            )
        )

    if "freshness" in facts:
        fr = facts["freshness"]
        breached = bool(fr["sla_breached"])
        results.append(
            RuleResult(
                rule_id="DQ_G9_SIMULATED_INGESTION_SLA",
                metric_group="GROUP_9_SIMULATED_FRESHNESS",
                rule_name="Simulated ingestion delay must not exceed SLA threshold",
                status=DQStatus.FAIL if breached else DQStatus.PASS,
                observed_value=fr["calculated_delay_hours"],
                expected_value=f"<={fr['sla_threshold_hours']}",
                comparison_operator="<=",
                severity=Severity.MEDIUM,
                evidence=fr,
                explanation="Simulated ingestion arrival delay exceeded configured SLA threshold (event timestamps unchanged).",
            )
        )
    else:
        results.append(
            RuleResult(
                rule_id="DQ_G9_SIMULATED_INGESTION_SLA",
                metric_group="GROUP_9_SIMULATED_FRESHNESS",
                rule_name="Simulated ingestion delay must not exceed SLA threshold",
                status=DQStatus.DEFERRED,
                observed_value=None,
                expected_value=None,
                comparison_operator="N/A",
                severity=Severity.LOW,
                evidence={},
                explanation="Deferred: explicit simulated/real ingestion arrival metadata is unavailable.",
            )
        )

    if "control_verification_report" in facts:
        results.append(
            RuleResult(
                rule_id="DQ_CONTROL_BASELINE_BEHAVIOUR_OBSERVED",
                metric_group="GROUP_8_VOLUME_AND_MISSING_BATCH",
                rule_name="Observed legitimate-behaviour control report verified",
                status=DQStatus.INFORMATIONAL,
                observed_value=True,
                expected_value=True,
                comparison_operator="==",
                severity=Severity.LOW,
                evidence=facts["control_verification_report"],
                explanation="Control report contains baseline-expected characteristics; no deterministic fault detected.",
            )
        )

    return results, evidence_artifacts


def _evaluate_baseline_rules(bm: dict[str, Any], recon_diff: int) -> list[RuleResult]:
    """Evaluate all contract & invariant rules on the full clean baseline."""
    rules: list[RuleResult] = []
    rec = bm["reconciliation"]
    qm = bm["quantity"]
    pm = bm["price"]
    im = bm["identifiers_and_dates"]
    sm = bm["schema_and_consistency"]
    cm = bm["calendar_and_volume"]

    def check(rid: str, gid: str, name: str, obs: Any, exp: Any, sev: Severity, expl: str) -> None:
        passed = obs == exp
        rules.append(
            RuleResult(
                rule_id=rid,
                metric_group=gid,
                rule_name=name,
                status=DQStatus.PASS if passed else DQStatus.FAIL,
                observed_value=obs,
                expected_value=exp,
                comparison_operator="==",
                severity=sev,
                evidence={"observed": obs, "expected": exp},
                explanation=expl,
            )
        )

    req_nulls = sum(bm["raw_nulls"][c] for c in ("Invoice", "StockCode", "Quantity", "InvoiceDate", "Price", "Country"))
    check("DQ_G1_REQUIRED_FIELDS_NON_NULL", "GROUP_1_COLUMN_NULL_RATES", "Required raw fields contain zero NULLs", req_nulls, 0, Severity.CRITICAL, "Invoice, StockCode, Quantity, InvoiceDate, Price, and Country must be non-NULL.")
    check("DQ_G1_NO_BLANK_TEXT", "GROUP_1_COLUMN_NULL_RATES", "Zero empty or whitespace-only raw text strings", sum(bm["raw_blanks"].values()) + sum(bm["raw_ws"].values()), 0, Severity.MEDIUM, "Blank/whitespace text must stay distinct from SQL NULL.")
    rules.append(
        RuleResult(
            rule_id="DQ_G1_EXPECTED_CUSTOMER_ID_NULLS",
            metric_group="GROUP_1_COLUMN_NULL_RATES",
            rule_name="Baseline Customer ID missingness (informational)",
            status=DQStatus.INFORMATIONAL,
            observed_value=bm["raw_nulls"]["Customer ID"],
            expected_value=243007,
            comparison_operator="==",
            severity=Severity.LOW,
            evidence={"raw_nulls": bm["raw_nulls"]["Customer ID"], "canonical_nulls": bm["canon_nulls"]["Customer ID"]},
            explanation="Guest checkouts legitimately lack Customer ID (~22.77% raw); not treated as a fault.",
        )
    )

    check("DQ_G2_CANONICAL_EXACT_DUPS_ZERO", "GROUP_2_EXACT_AND_OVERLAP_DUPLICATES", "Zero exact 8-column duplicates remain in canonical staging", bm["canon_exact_dups_remaining"], 0, Severity.CRITICAL, "Canonical staging must contain zero exact duplicates after authority + dedup.")
    check("DQ_G2_OVERLAP_EXACT_COUNT", "GROUP_2_EXACT_AND_OVERLAP_DUPLICATES", "Cross-sheet Dec 1-9 overlap equals 22,523 rows", rec["superseded_overlap"], 22523, Severity.HIGH, "Sheet 1 Dec 1-9 overlap superseded by Sheet 2 authority.")

    rp = bm["repeated_pairs"]
    rules.append(
        RuleResult(
            rule_id="DQ_G3_REPEATED_PAIRS_BASELINE",
            metric_group="GROUP_3_REPEATED_INVOICE_STOCKCODE",
            rule_name="Repeated (Invoice, StockCode) pairs preserved (informational)",
            status=DQStatus.INFORMATIONAL,
            observed_value=rp["primary_original_pairs"],
            expected_value=11162,
            comparison_operator="==",
            severity=Severity.LOW,
            evidence=rp,
            explanation="Legitimate multi-line repeated pairs are retained and never auto-deleted.",
        )
    )

    check("DQ_G4_ZERO_QUANTITY_FORBIDDEN", "GROUP_4_INVALID_QUANTITY", "Zero-quantity rows must equal 0", qm["raw_zero"], 0, Severity.HIGH, "Zero quantity violates sale/return/adjustment semantics.")
    check("DQ_G4_NON_INTEGRAL_QUANTITY_FORBIDDEN", "GROUP_4_INVALID_QUANTITY", "Non-integral quantity rows must equal 0", qm["raw_non_integral"], 0, Severity.HIGH, "Quantity must be strictly integral.")
    check("DQ_G7_WRITEOFF_PRECEDENCE", "GROUP_7_SCHEMA_AND_INVOICE_CONSISTENCY", "Non-C negative-qty zero-price write-offs remain INVENTORY_ADJUSTMENT", qm["misclassified_writeoffs"], 0, Severity.HIGH, "Step 4 must run before Step 6 ZERO_PRICE_LINE.")

    check("DQ_G5_PRICE_PARSEABLE", "GROUP_5_INVALID_PRICE", "Zero price parse errors", pm["raw_parse_errors"], 0, Severity.HIGH, "All prices must parse as exact Decimal.")
    check("DQ_G5_VALID_SALE_POSITIVE_PRICE", "GROUP_5_INVALID_PRICE", "Zero non-positive prices in VALID_SALE", pm["valid_sale_non_pos"], 0, Severity.CRITICAL, "VALID_SALE requires strictly positive unit price.")
    check("DQ_G5_NON_A_NEGATIVE_PRICE_ZERO", "GROUP_5_INVALID_PRICE", "Zero negative prices outside A-prefix invoices", pm["non_a_negative"], 0, Severity.HIGH, "Only A-prefix bad-debt entries carry negative prices.")

    check("DQ_G6_RAW_DATES_VALID", "GROUP_6_INVALID_DATE_AND_ID_FORMATS", "Zero invalid raw InvoiceDate values", im["raw_invalid_invoice_dates"], 0, Severity.HIGH, "All raw rows must contain valid InvoiceDate.")
    check("DQ_G6_CUSTOMER_ID_FORMAT", "GROUP_6_INVALID_DATE_AND_ID_FORMATS", "Non-NULL Customer IDs must be 5-digit text without .0", im["raw_invalid_customer_ids"] + im["raw_customer_id_float_repr"], 0, Severity.HIGH, "Customer IDs stay exact 5-digit identifiers.")
    check("DQ_G7_NO_UNKNOWN_LEAKAGE", "GROUP_7_SCHEMA_AND_INVOICE_CONSISTENCY", "UNKNOWN/UNRESOLVED StockCodes excluded from VALID_SALE", im["leaked_unknown_unresolved"], 0, Severity.HIGH, "Step 5 quarantine prevents unknown/unresolved leakage into VALID_SALE.")

    check("DQ_G7_SOURCE_SCHEMA_CONTRACT", "GROUP_7_SCHEMA_AND_INVOICE_CONSISTENCY", "Source headers match approved 8-column contract", sm["observed_headers"], sm["expected_headers"], Severity.CRITICAL, "Exact contracted source headers must be present.")
    check("DQ_G7_INVOICE_CONSISTENCY", "GROUP_7_SCHEMA_AND_INVOICE_CONSISTENCY", "Zero multi-country/multi-customer/mixed-null/multi-date/mixed-sign invoices", sm["multi_country_invoices"] + sm["multi_customer_invoices"] + sm["mixed_null_customer_invoices"] + sm["multi_date_invoices"] + sm["mixed_sign_invoices"], 0, Severity.HIGH, "Invoice-level consistency invariants hold across all invoices.")

    check("DQ_G8_RECONCILIATION_BALANCES", "GROUP_8_VOLUME_AND_MISSING_BATCH", "Raw = superseded + duplicates removed + canonical", recon_diff, 0, Severity.CRITICAL, "Exact row reconciliation must have zero residual.")
    check("DQ_G8_MISSING_TRADING_DAYS_ZERO", "GROUP_8_VOLUME_AND_MISSING_BATCH", "Zero missing expected trading days", cm["missing_expected_trading_days"], 0, Severity.HIGH, "Legitimate closures excluded; all 604 expected trading days present.")

    rules.append(
        RuleResult(
            rule_id="DQ_G9_SIMULATED_INGESTION_SLA",
            metric_group="GROUP_9_SIMULATED_FRESHNESS",
            rule_name="Simulated ingestion freshness deferred for static archive",
            status=DQStatus.DEFERRED,
            observed_value=None,
            expected_value=None,
            comparison_operator="N/A",
            severity=Severity.LOW,
            evidence={},
            explanation="Static Online Retail II workbook lacks historical ingestion arrival timestamps.",
        )
    )

    return rules

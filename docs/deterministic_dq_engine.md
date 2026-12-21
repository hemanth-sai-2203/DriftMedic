# DriftMedic — Phase 11 Deterministic Data Quality Engine

**Package:** `analytics/dq_engine/` (`ENGINE_VERSION = 1.0.0`, `RULESET_VERSION = 1.0.0`)  
**Default Output Root:** `data/processed/dq_evaluations/` (gitignored via `data/processed/*`)  
**Scope:** Offline, read-only, deterministic DQ evaluation only (no statistical/ML anomaly detection, lineage, root-cause analysis, or agents).

---

## 1. Architecture

```text
analytics/dq_engine/
  __init__.py                  # Public exports (DQEvaluator, DQStatus, EvaluationSummary, etc.)
  models.py                    # MetricObservation, RuleResult, EvaluationInput, EvaluationSummary, APPROVED_DQ_GROUPS
  baseline.py                  # Full clean-baseline metrics reusing analytics/fault_injection/baseline.py
  inputs.py                    # Pre/post input SHA-256 verification guaranteeing read-only execution
  evidence.py                  # Inline (<=50 rows) or checksummed .jsonl.gz evidence artifacts
  metrics.py                   # 9-group deterministic metric calculator (baseline & artifact modes)
  rules.py                     # Deterministic contract, invariant, and baseline-comparison rule registry
  evaluator.py                 # DQEvaluator & overall_status aggregation
  reports.py                   # Deterministic JSON + Markdown report writer, validator & comparator
  cli.py                       # CLI: evaluate-baseline, evaluate-run, evaluate-artifact, show, list, validate, compare
  adapters/
    __init__.py
    baseline_adapter.py        # Immutable Phase 3 baseline input adapter
    fault_run_adapter.py       # Phase 10 manifest/artifact adapter (zero ground-truth leakage)
```

---

## 2. Anti-Leakage Guarantee

Runtime evaluation **never** reads `expected_root_cause`, `expected_diagnosis`, `expected_evidence`, `expected_metrics`, `expected_outcome`, or `ground_truth_label` from Phase 9 or Phase 10 manifests, and **never** branches on `scenario_id` (`F01`–`F14`, `C01`–`C05`). Adapters expose only physical artifact paths, verified SHA-256 checksums, and provenance metadata.

---

## 3. Nine Approved DQ Metric Groups

1. `GROUP_1_COLUMN_NULL_RATES` — SQL NULLs vs. blank/whitespace strings; preserves baseline `243,007` raw / `235,151` canonical `Customer ID` NULLs as `INFORMATIONAL`.
2. `GROUP_2_EXACT_AND_OVERLAP_DUPLICATES` — Cross-sheet overlap (`22,523`), within-sheet duplicates (`6,865` / `5,268`), authority-dedup removal (`11,812`), canonical residual (`0`), and cross-batch SHA-256 replay checks.
3. `GROUP_3_REPEATED_INVOICE_STOCKCODE` — Primary original `(Invoice, StockCode)` (`11,162` pairs / `11,612` extra lines) and normalized diagnostic (`11,165` / `11,615`); never auto-deleted.
4. `GROUP_4_INVALID_QUANTITY` — Zero, non-integral, negative (`17,913` `CANCELLATION_RETURN` + `3,393` `INVENTORY_ADJUSTMENT`), compensating quantity mismatch, and write-off precedence checks.
5. `GROUP_5_INVALID_PRICE` — Exact `Decimal` parseability, zero (`6,202`), negative (`5`), 3-decimal (`18`), `VALID_SALE > 0`, non-`A` negative prices (`0`), and unit-price source mismatch.
6. `GROUP_6_INVALID_DATE_AND_ID_FORMATS` — Raw `InvoiceDate` validity, 5-digit text `Customer ID` (`824,364`, zero `.0`), `174` StockCode collisions, unknown/unresolved quarantine (`0` leaked), and `event_date` vs. raw `InvoiceDate::date`.
7. `GROUP_7_SCHEMA_AND_INVOICE_CONSISTENCY` — Exact 8-column source header contract, invoice-level consistency invariants (`0` violations), and `13` multi-country customers (`INFORMATIONAL`).
8. `GROUP_8_VOLUME_AND_MISSING_BATCH` — `1,067,371` raw / `1,033,036` canonical reconciliation (`0` residual), file checksum/count match, join fan-out, over-filtering row loss, `739`-day calendar (`604` active / `135` closed / `0` missing), `2009-12-05` special Saturday, and `2011-12-09` partial boundary day.
9. `GROUP_9_SIMULATED_FRESHNESS` — Evaluates `simulated_ingested_at_utc - expected_arrival_utc` vs. `sla_threshold_hours` when explicit replay metadata exists (`16.00h > 4.00h` SLA on F14); otherwise returns `DEFERRED`.

---

## 4. Verified Rule-to-Group Primary Mappings & Secondary Relationships

Following the Phase 11 final audit, three primary rule assignments were aligned with the approved taxonomy without altering detection semantics:
- **`DQ_G8_NO_DUPLICATE_BATCH_SHA256` (`F03`):** Primary group **`GROUP_8_VOLUME_AND_MISSING_BATCH`** (batch-identity integrity); retains secondary `GROUP_2_EXACT_AND_OVERLAP_DUPLICATES` duplicate-record observation (`cross_batch_exact_duplicate_rows`).
- **`DQ_G7_NO_UNKNOWN_STOCKCODE_IN_VALID_SALE` / `DQ_G7_NO_UNKNOWN_LEAKAGE` (`F07`):** Primary group **`GROUP_7_SCHEMA_AND_INVOICE_CONSISTENCY`** (classification-consistency contract); retains secondary `GROUP_6_INVALID_DATE_AND_ID_FORMATS` StockCode identifier observations (`unknown_stockcode_distinct_count`, `unresolved_stockcode_distinct_count`).
- **`DQ_G7_WRITEOFF_PRECEDENCE` (`F13`):** Primary group **`GROUP_7_SCHEMA_AND_INVOICE_CONSISTENCY`** (classification-precedence contract preserving `INVENTORY_ADJUSTMENT` `3,393 -> 0` and `ZERO_PRICE_LINE` `2,563 -> 5,956`); retains secondary `GROUP_4_INVALID_QUANTITY` adjustment observations.

## 5. Overall-Status Aggregation & Evidence

- Any `FAIL` rule -> `overall_status = FAIL`.
- Otherwise any `PASS` or `INFORMATIONAL` rule -> `overall_status = PASS` (`DEFERRED` Group 9 never fails a clean historical baseline).
- Otherwise any `DEFERRED` rule -> `DEFERRED`.
- Failed rules with `> 50` offending rows write deterministic gzipped evidence artifacts (`mtime=0`) under `data/processed/dq_evaluations/evidence/<evaluation_id>/` with SHA-256 checksums.

---

## 5. CLI Usage

```bash
python -m analytics.dq_engine.cli evaluate-baseline
python -m analytics.dq_engine.cli evaluate-run <run_id>
python -m analytics.dq_engine.cli evaluate-artifact <path_to_artifact>
python -m analytics.dq_engine.cli list
python -m analytics.dq_engine.cli show <evaluation_id>
python -m analytics.dq_engine.cli validate <evaluation_id>
python -m analytics.dq_engine.cli compare <evaluation_id_1> <evaluation_id_2>
```

---

## 6. Deterministic DQ vs. Phase 12 Anomaly Detection & Known Limitations

- Phase 11 evaluates **deterministic** contracts, invariants, exact checksums, and fixed baseline comparisons only. It does **not** compute z-scores, rolling seasonal baselines, or ML anomaly scores (deferred to Phase 12).
- Group 9 remains `DEFERRED` on static archive inputs lacking explicit ingestion timestamps.

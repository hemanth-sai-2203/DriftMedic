# DriftMedic — Data Quality Baseline (`int_online_retail_ii__dq_baseline`)

**Environment:** Neon PostgreSQL 18.7 (`dev` branch `br-muddy-flower-bi2kleeb`, database `driftmedic_dev`)  
**Model:** `intermediate.int_online_retail_ii__dq_baseline` (`materialized='table'`, 66 metric rows)  
**Source Batch:** `online_retail_ii_raw_bcbe73b35f5b`  
**Authoritative Contract:** [`docs/dataset_contract.md`](dataset_contract.md) (Section 10)

---

## 1. Purpose and Scope

`int_online_retail_ii__dq_baseline` provides a reproducible, SQL-based baseline measurement table for the Online Retail II pipeline (`raw` -> `staging` -> `intermediate` -> `marts`). It implements **Groups 1–8** of the approved DriftMedic data-quality metric catalogue and explicitly registers **Group 9** as `DEFERRED`.

### Materialization and Performance Design
- **Materialization:** `table` in schema `intermediate`.
- **Rationale:** Computing Groups 1–8 scans `raw.online_retail_ii` (`1,067,371` rows), `staging.stg_online_retail_ii__source_audit` (view over `1,067,371` rows), and `staging.stg_online_retail_ii` (`1,033,036` rows). Materializing the baseline as a table using single-pass CTE aggregations per relation avoids repeated full-table scans (~21s build time) and gives downstream fault-injection validation and deterministic DQ detectors fast, reproducible read access.
- **Numeric Precision:** All counts, denominators, rates (`NUMERIC(18, 8)`), and expected baselines (`NUMERIC(18, 3)`) use exact PostgreSQL `NUMERIC` arithmetic with `NULLIF(denominator, 0)`—never floating-point types.

---

## 2. Classification and Status Semantics

Each row distinguishes **what kind of baseline a metric represents** (`baseline_category`) from **how the current measurement compares** (`comparison_status`):

| Column | Values | Meaning |
|---|---|---|
| `baseline_category` | `HARD_INVARIANT` | Structural, relational, or pipeline-consistency rule that must hold (e.g., `0` multi-country invoices, `0` canonical exact duplicates). |
| | `APPROVED_EXPECTATION` | Verified fixed-snapshot contract count from Phase 2 profiling/reconciliation (e.g., `243,007` raw `Customer ID` NULLs, `11,812` duplicates removed). |
| | `EMPIRICAL_CHARACTERISTIC` | Observed dataset behavior tracked for monitoring/context without asserting a strict pass/fail invariant (e.g., `13` multi-country customers, `6,014` canonical zero-price rows). |
| | `DEFERRED_CAPABILITY` | Metric group intentionally unimplemented until batch-replay infrastructure exists (Group 9). |
| `comparison_status` | `BASELINE_MATCH` | `observed_value = expected_baseline_value` for a `HARD_INVARIANT` or `APPROVED_EXPECTATION`. |
| | `BASELINE_DEVIATION` | `observed_value <> expected_baseline_value` for a `HARD_INVARIANT` or `APPROVED_EXPECTATION`. |
| | `INFORMATIONAL` | `EMPIRICAL_CHARACTERISTIC` tracked for context and drift comparison. |
| | `DEFERRED` | `measurement_status = 'DEFERRED'` (Group 9). |
| | `NOT_APPLICABLE` | No expected baseline applies. |

---

## 3. Source Lineage & Measurement Scopes

Measurements never mix scopes or silently deduplicate/normalize raw source data:

| `measurement_scope` | Source Relation(s) | Row / Entity Grain |
|---|---|---|
| `RAW` | `raw.online_retail_ii` | `1,067,371` raw source rows (`525,461` Sheet 1 + `541,910` Sheet 2) |
| `RAW_SCHEMA` | `information_schema.columns` | `13` columns on `raw.online_retail_ii` |
| `SOURCE_AUDIT` | `staging.stg_online_retail_ii__source_audit` | `1,067,371` audited rows with `source_authority_status` & `is_exact_duplicate` |
| `CANONICAL_STAGING` | `staging.stg_online_retail_ii` | `1,033,036` deduplicated, classified rows; `53,628` invoices; `5,942` customers; `5,131` StockCodes |
| `OPS_METADATA` | `ops.ingestion_batches`, `ops.ingestion_batch_files` | `1` batch row, `2` worksheet file rows |
| `CALENDAR_SPINE` | `marts.dim_trading_calendar` vs `stg_online_retail_ii` | `604` expected trading days |
| `DEFERRED` | None (no fabricated freshness) | Placeholder row for Group 9 |

---

## 4. Metric Catalogue & Verified Baseline Values

All **66** rows in `intermediate.int_online_retail_ii__dq_baseline` have unique `(metric_group, metric_name, measurement_scope, source_batch_id)` keys. Summary: **52 `BASELINE_MATCH`**, **13 `INFORMATIONAL`**, **1 `DEFERRED`**, **0 `BASELINE_DEVIATION`**.

### Group 1 — Column NULL Rates & Blank-String Semantics (`GROUP_1_COLUMN_NULL_RATES`)
- **NULL vs. Blank-String Audit:** Across all five text fields (`invoice`, `stock_code`, `description`, `customer_id`, `country`) in both `raw.online_retail_ii` and `staging.stg_online_retail_ii`, there are **0** empty strings (`''`) and **0** whitespace-only strings (`btrim(col) = ''`). `raw_text_blank_or_whitespace_count = 0` (`HARD_INVARIANT`) explicitly monitors blank/whitespace strings without double-counting SQL `NULL`s.
- **`RAW` scope (denom = `1,067,371`):** `invoice`, `stock_code`, `quantity`, `invoice_date`, `price`, and `country` all have `0` NULLs (`HARD_INVARIANT`, `BASELINE_MATCH`). `description` has `4,382` NULLs (`0.00410541`); `customer_id` has `243,007` NULLs (`0.22766873`) (`APPROVED_EXPECTATION`, `BASELINE_MATCH`).
- **`CANONICAL_STAGING` scope (denom = `1,033,036`):** `canonical_required_field_null_count = 0` (`HARD_INVARIANT`), `canonical_description_null_count = 4,275` (`0.00413829`), `canonical_customer_id_null_count = 235,151` (`0.22763098`) (`APPROVED_EXPECTATION`, `BASELINE_MATCH`).

### Group 2 — Exact & Overlap Duplicate Rate (`GROUP_2_EXACT_AND_OVERLAP_DUPLICATES`)
- **Cross-sheet Dec 1–9, 2010 overlap:** `22,523` Sheet 1 rows superseded (`SUPERSEDED_BY_SHEET_AUTHORITY`) and `22,523` Sheet 2 rows retained (`APPROVED_EXPECTATION`, `BASELINE_MATCH`).
- **Within-sheet exact 8-column duplicates:** `6,865` in `Year 2009-2010` (denom = `525,461`, `0.01306472`) and `5,268` in `Year 2010-2011` (denom = `541,910`, `0.00972117`).
- **Deduplication without double-counting the `321` shared overlap duplicates:** `exact_duplicates_removed_after_authority_count = 11,812` (`6,544` pre-Dec Sheet 1 + `5,268` Sheet 2; denom = `1,067,371`).
- **Canonical staging residual:** `canonical_exact_duplicates_remaining_count = 0` (`HARD_INVARIANT`, `BASELINE_MATCH`).

### Group 3 — Repeated `(Invoice, StockCode)` Rate (`GROUP_3_REPEATED_INVOICE_STOCKCODE`)
- **Key Audit & Approved Choice:** Original `(invoice, stock_code)` (matching `stg_online_retail_ii.is_repeated_invoice_stock`) is retained as the **primary** Group 3 measurement, while normalized `(invoice_normalized, stock_code_normalized)` is retained as a clearly labelled diagnostic matching Phase 2 profiling (3 pairs differ only in `stock_code` case/whitespace):
  - **Primary — Original `(invoice, stock_code)`:** `repeated_invoice_stock_pair_count = 11,162` (denom = `1,021,424`, `BASELINE_MATCH`), `repeated_invoice_stock_extra_lines_count = 11,612` (denom = `1,033,036`, `BASELINE_MATCH`), `repeated_invoice_stock_lines_total_count = 22,774` (`BASELINE_MATCH`), `repeated_invoice_stock_differing_qty_pairs_count = 10,967` (`INFORMATIONAL`), `repeated_invoice_stock_differing_price_pairs_count = 929` (`INFORMATIONAL`).
  - **Diagnostic — Normalized `(invoice_normalized, stock_code_normalized)`:** `repeated_invoice_stock_normalized_pair_count = 11,165`, `repeated_invoice_stock_normalized_extra_lines_count = 11,615` (`INFORMATIONAL`, matching `docs/dataset_contract.md` / Phase 2 profiling).
- **Policy:** Repeated pairs are legitimate multi-line entries and are never auto-deleted.

### Group 4 — Invalid Quantity Rate (`GROUP_4_INVALID_QUANTITY`)
- **`RAW` (denom = `1,067,371`):** `raw_quantity_zero_count = 0`, `raw_quantity_non_integral_count = 0` (`HARD_INVARIANT`), `raw_quantity_negative_count = 22,950` (`APPROVED_EXPECTATION`).
- **`CANONICAL_STAGING` (denom = `1,033,036`):** `canonical_quantity_zero_count = 0`, `canonical_neg_qty_non_c_priced_count = 0` (`HARD_INVARIANT`); `canonical_neg_qty_inventory_adjustment_count = 3,393` (`APPROVED_EXPECTATION`); `canonical_quantity_negative_total_count = 22,496` and `canonical_neg_qty_cancellation_return_count = 17,913` (`INFORMATIONAL`).

### Group 5 — Invalid Price Rate (`GROUP_5_INVALID_PRICE`)
- **`RAW` (denom = `1,067,371`):** `raw_price_zero_count = 6,202`, `raw_price_negative_count = 5`, `raw_price_three_decimals_count = 18` (`APPROVED_EXPECTATION`).
- **`CANONICAL_STAGING` (denom = `1,033,036`):** `canonical_price_negative_non_a_prefix_count = 0`, `canonical_price_zero_valid_sale_count = 0` (`HARD_INVARIANT`); `canonical_price_negative_count = 5` (`APPROVED_EXPECTATION`); `canonical_price_zero_count = 6,014` and `canonical_price_three_decimals_count = 18` (`INFORMATIONAL`).

### Group 6 — Invalid Date and Identifier Formats (`GROUP_6_INVALID_DATE_AND_ID_FORMATS`)
- **`RAW`:** `raw_stockcode_normalization_collision_count = 174` (denom = `5,131` normalized codes), `raw_customer_id_valid_5_digit_count = 824,364` (denom = `1,067,371`), `raw_customer_id_non_5_digit_count = 0` (denom = `824,364`, `HARD_INVARIANT`).
- **`CANONICAL_STAGING`:** `canonical_invalid_invoice_format_count = 0` (`HARD_INVARIANT`), `canonical_unknown_stockcode_distinct_count = 2` (`C3`, `GIFT`; denom = `5,131`), `canonical_unknown_stockcode_row_count = 2`, `canonical_unresolved_stockcode_distinct_count = 36`, `canonical_unresolved_stockcode_row_count = 179`, `canonical_non_merch_pattern_distinct_count = 63` (`INFORMATIONAL`).

### Group 7 — Schema and Invoice Consistency (`GROUP_7_SCHEMA_AND_INVOICE_CONSISTENCY`)
- **`RAW_SCHEMA`:** `raw_schema_valid_column_count = 13` / `13` (`HARD_INVARIANT`).
- **`CANONICAL_STAGING` (denom = `53,628` invoices):** `multi_country_invoice_count = 0`, `multi_customer_invoice_count = 0`, `mixed_null_customer_invoice_count = 0`, `multi_date_invoice_count = 0`, `mixed_sign_invoice_count = 0` (all `HARD_INVARIANT`, `BASELINE_MATCH`).
- **Informational customer check (denom = `5,942` customers):** `multi_country_customer_count = 13` (`EMPIRICAL_CHARACTERISTIC`, `INFORMATIONAL`; explicitly permitted).

### Group 8 — Raw and Deduplicated Volume + Missing Batch (`GROUP_8_VOLUME_AND_MISSING_BATCH`)
- **`OPS_METADATA`:** `ops_expected_batch_present_count = 1` / `1`, `ops_valid_batch_file_count = 2` / `2` (`HARD_INVARIANT`).
- **Volume reconciliation:** `raw_total_row_count = 1,067,371`, `source_audit_total_row_count = 1,067,371`, `authoritative_pre_dedup_row_count = 1,044,848`, `canonical_staging_row_count = 1,033,036`, `raw_to_canonical_reconciliation_diff = 0` (`HARD_INVARIANT`).
- **`CALENDAR_SPINE`:** `missing_expected_trading_days_count = 0` / `604` expected trading days (`HARD_INVARIANT`).

### Group 9 — Simulated Event/Ingestion Freshness (`GROUP_9_SIMULATED_FRESHNESS`)
- **Status:** `DEFERRED` (`observed_value = NULL`, `denominator = NULL`, `observed_rate = NULL`, `expected_baseline_value = NULL`).
- **Reason:** The static UCI Online Retail II workbook ends in December 2011 and contains no real-time ingestion timestamps. Freshness is never fabricated from `invoice_date` or `loaded_at_utc` and will be activated when simulated batch-replay infrastructure is introduced.

---

## 5. Known Limitations and Nuances

1. **Repeated `(Invoice, StockCode)` raw vs. normalized key:** `staging.stg_online_retail_ii` computes `is_repeated_invoice_stock` over raw `(invoice, stock_code)` (`22,774` rows), whereas Phase 2 profiling and Group 3's `11,165` / `11,615` counts group by `(invoice_normalized, stock_code_normalized)` (3 pairs differ only in `stock_code` case/whitespace). Both are documented explicitly.
2. **Static archive snapshot:** `APPROVED_EXPECTATION` baselines reflect the verified `online_retail_ii_raw_bcbe73b35f5b` snapshot; `HARD_INVARIANT` checks generalize to any batch.
3. **Calendar & unresolved codes:** `14` holiday/shutdown closures remain `INFERRED_FROM_DATA`, and `36` unresolved + `2` unknown StockCodes remain excluded from merchandise sales KPIs.

---

## 6. How This Supports Phase 9 and Phase 11

- **Phase 9 (Fault-Scenario Design):** Every injected fault (e.g., duplicate-row burst, NULL-rate spike, negative price outside `A`-prefix, missing batch/trading day, schema drift, join fan-out) maps directly to measurable shifts in `observed_value`, `observed_rate`, and `comparison_status = 'BASELINE_DEVIATION'` across Groups 1–8.
- **Phase 11 (Deterministic DQ Detection):** The deterministic detector will evaluate `HARD_INVARIANT` violations immediately as incidents, compare `EMPIRICAL_CHARACTERISTIC` rates (such as `Customer ID` NULLs or repeated `(Invoice, StockCode)` rates) against causal rolling baselines, and consume Group 9 once batch-replay simulation is enabled.

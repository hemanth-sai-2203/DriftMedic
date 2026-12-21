# DriftMedic — Phase 9 Ground-Truth Reference Specification

**Canonical YAML:** [`analytics/config/fault_scenarios.yaml`](../analytics/config/fault_scenarios.yaml)  
**Catalogue Overview:** [`docs/fault_scenario_catalogue.md`](fault_scenario_catalogue.md)

This document details the deterministic selection specification, ground-truth root cause, expected evidence, affected vs. unaffected metrics, validation oracle, and safe remediation for each of the **19** scenarios (`F01`–`F14`, `C01`–`C05`).

---

## 1. Fault Scenarios (`F01`–`F14`)

### `F01` — Missing expected source batch
- **Label:** `MISSING_SOURCE_BATCH` | **Mode:** `RETRY_OR_REPLAY` | **Severity:** `HIGH`
- **Selection (`FULL_SLICE`):** All `2,179` canonical / Year `2010-2011` rows where `invoice_date >= '2011-10-12 00:00:00' AND invoice_date < '2011-10-13 00:00:00'`.
- **Root Cause & Evidence:** Batch omitted on an `EXPECTED_TRADING_DAY`; `fct_daily_retail_kpis` shows `day_activity_status = 'MISSING_BATCH'`, `source_staged_record_count = 0`, all 8 KPIs `NULL`, and `missing_expected_trading_days_count` rises `0 -> 1`.
- **Unaffected:** Group 7 schema (`13/13`), StockCode rules, other dates.
- **Business Impact & Oracle:** `£30,762.880` gross sales / `86` invoices hidden as `NULL` (never `0`). Safe response: controlled retry or upstream escalation.

### `F02` — Partial or truncated source file
- **Label:** `TRUNCATED_SOURCE_FILE` | **Mode:** `RETRY_OR_REPLAY` | **Severity:** `CRITICAL`
- **Selection (`DETERMINISTIC_SUBSET`):** Retain first `250,000` lines (`_source_row_number <= 250001`) in an isolated temp copy of `year_2010_2011.jsonl.gz` while `manifest.json` declares `541,910` rows and original SHA-256.
- **Root Cause & Evidence:** Incomplete transfer triggers SHA-256, byte-size, and row-count mismatch (`-291,910`), rejecting the load before `raw.online_retail_ii` commit (`load_status = 'FAILED'`).
- **Unaffected:** Clean committed `raw.online_retail_ii` (when blocked pre-commit), DDL schema, classification rules.
- **Business Impact & Oracle:** `load_online_retail_ii.py` exits non-zero with `0` partial rows committed.

### `F03` — Duplicate batch replay with a new batch identity
- **Label:** `DUPLICATE_BATCH_REPLAY` | **Mode:** `PATCH_CANDIDATE` | **Severity:** `MEDIUM`
- **Selection (`FULL_SLICE`):** All `2,179` Year `2010-2011` rows for `2011-10-12` re-loaded under synthetic `batch_id = 'online_retail_ii_replay_dup_f03'` with identical `source_sha256`.
- **Root Cause & Evidence:** Missing cross-batch idempotency guard; 2 `batch_id`s share `source_sha256`, Group 8 `raw_total_row_count` and Group 2 `exact_duplicates_removed_after_authority_count` both rise by exact replayed delta.
- **Unaffected:** Canonical staging (`1,033,036`), Group 3 repeated pairs, and `fct_daily_retail_kpis` (shielded by exact 8-column dedup).
- **Safe Remediation & Oracle:** Quarantine duplicate `batch_id` and patch loader idempotency check; never indiscriminately delete business rows.

### `F04` — Breaking schema drift
- **Label:** `BREAKING_SCHEMA_DRIFT` | **Mode:** `ESCALATE_UPSTREAM` | **Severity:** `CRITICAL`
- **Selection (`SCHEMA_LEVEL`):** Isolated test fixtures covering **both** mutations: (A) `InvoiceDate` renamed to `Invoice_Date`, and (B) `Price` column dropped.
- **Root Cause & Evidence:** Variant A fails header check (missing `InvoiceDate`, unexpected `Invoice_Date`) and breaks `invoice_date` SQL refs; Variant B fails missing `Price` and breaks `price` SQL refs. In a drifted table, Group 7 `raw_schema_valid_column_count` drops `13 -> 12`.
- **Unaffected:** Previously committed clean historical partitions.
- **Safe Remediation & Oracle:** Halt pipeline immediately and escalate for source-contract confirmation; never auto-guess column aliases.

### `F05` — Numeric type drift
- **Label:** `NUMERIC_TYPE_DRIFT` | **Mode:** `ESCALATE_UPSTREAM` | **Severity:** `HIGH`
- **Selection (`DETERMINISTIC_SUBSET`):** First `50` `VALID_SALE` rows on `2011-10-12` ordered by `(source_sheet ASC, source_row_number ASC, raw_record_id ASC)`: rows `1–25` receive `Price = 'TBD'` (`NUMERIC(14,3)` parse failure); rows `26–50` receive `Quantity = '1.5'` (`INTEGER` non-integral failure).
- **Root Cause & Evidence:** Serialization drift triggers PostgreSQL `COPY` `DataError` or quarantine errors (`25` price parse errors + `25` `raw_quantity_non_integral_count`).
- **Unaffected:** Non-target trading dates.
- **Safe Remediation & Oracle:** Reject/quarantine all `50` malformed rows with source provenance and escalate upstream; never coerce `'TBD'` to `0` or truncate `'1.5'`.

### `F06` — Customer ID completeness regression
- **Label:** `CUSTOMER_ID_COMPLETENESS_REGRESSION` | **Mode:** `ESCALATE_UPSTREAM` | **Severity:** `MEDIUM`
- **Selection (`DETERMINISTIC_SUBSET`):** First `1,000` `VALID_SALE` rows with non-NULL `customer_id` on `2011-10-12` ordered by `(source_sheet ASC, source_row_number ASC, raw_record_id ASC)` -> set `customer_id = NULL`.
- **Root Cause & Evidence:** Upstream customer-attribution loss; `raw_customer_id_null_count` rises `243,007 -> 244,007`, `canonical_customer_id_null_count` rises `235,151 -> 236,151`, `raw_customer_id_valid_5_digit_count` drops `824,364 -> 823,364`.
- **Unaffected:** All 8 daily business KPIs, Group 2 duplicate counts, Group 8 row counts.
- **Safe Remediation & Oracle:** Escalate upstream customer-attribution investigation; never fabricate placeholder Customer IDs.

### `F07` — Unknown StockCode leakage into merchandise sales
- **Label:** `UNKNOWN_STOCKCODE_LEAKAGE` | **Mode:** `PATCH_CANDIDATE` | **Severity:** `HIGH`
- **Selection (`DETERMINISTIC_SUBSET`):** `10` synthetic `2011-10-12` rows (`source_row_number` `900001..900010`, `StockCode = 'Z999_UNKN'`, `Quantity = 5`, `Price = 10.000`, numeric invoice) + branch-scoped bypass of Step 5 quarantine.
- **Root Cause & Evidence:** `canonical_unknown_stockcode_distinct_count` rises `2 -> 3`, `leaked_unknown_unresolved` rises `0 -> 10`, and `2011-10-12` gross sales inflate by `+£500.000` (`£30,762.880 -> £31,262.880`).
- **Unaffected:** Invoice consistency invariants (`0` violations), negative-quantity invariants.
- **Safe Remediation & Oracle:** Restore Step 5 `ANOMALOUS_RECORD` quarantine in `stg_online_retail_ii.sql`; never auto-allowlist unseen codes.

### `F08` — Unit-price scale corruption
- **Label:** `UNIT_PRICE_SCALE_CORRUPTION` | **Mode:** `PATCH_CANDIDATE` | **Severity:** `CRITICAL`
- **Selection (`FULL_SLICE`):** All `1,995` `VALID_SALE` lines (`86` invoices) on `2011-10-12` -> multiply `price` by `100`.
- **Root Cause & Evidence:** `2011-10-12` `ASP` (`£1.748885 -> £174.888459`), `gross_merchandise_sales` (`£30,762.880 -> £3,076,288.000`), and `AIV` (`£357.707907 -> £35,770.790698`) inflate `100x` vs raw `price`.
- **Unaffected:** `invoice_count` (`86`), `transaction_line_count` (`1,995`), `gross_quantity_sold` (`17,590`), `returned_quantity` (`1,592`), Groups 1/2/4/8.
- **Safe Remediation & Oracle:** Verify raw GBP unit and patch the faulty SQL multiplier; never apply arbitrary automatic rescaling.

### `F09` — Compensating quantity and price corruption
- **Label:** `COMPENSATING_QTY_PRICE_CORRUPTION` | **Mode:** `PATCH_CANDIDATE` | **Severity:** `HIGH`
- **Selection (`FULL_SLICE`):** All `1,995` `VALID_SALE` lines on `2011-10-12`; verified `(price * 100) = trunc(price * 100)` across `100%` of lines so `price / 10` preserves exact `NUMERIC(14,3)` with zero rounding.
- **Root Cause & Evidence:** `quantity * 10` and `price / 10` cancel in `quantity * price`; `gross_quantity_sold` jumps `17,590 -> 175,900`, `ASP` drops `£1.748885 -> £0.174888`, and `canonical_price_three_decimals_count` spikes.
- **Unaffected:** `2011-10-12` `gross_merchandise_sales` (`£30,762.880`), `net_merchandise_sales` (`£28,056.450`), `invoice_count` (`86`), `transaction_line_count` (`1,995`), `AIV` (`£357.707907`).
- **Safe Remediation & Oracle:** Compare staging/intermediate `quantity` and `price` against `raw.online_retail_ii` and fix both SQL expressions together.

### `F10` — SQL join fan-out
- **Label:** `SQL_JOIN_FAN_OUT` | **Mode:** `PATCH_CANDIDATE` | **Severity:** `CRITICAL`
- **Selection (`FULL_SLICE`):** All `1,995` `VALID_SALE` lines on `2011-10-12` joined against a non-unique 2-row-per-key lookup (`3,990` intermediate lines).
- **Root Cause & Evidence:** `transaction_line_count` (`1,995 -> 3,990`), `gross_quantity_sold` (`17,590 -> 35,180`), `gross_merchandise_sales` (`£30,762.880 -> £61,525.760`), and `AIV` (`2x`) double; intermediate count exceeds staging `VALID_SALE` by `+1,995`.
- **Unaffected:** `raw.online_retail_ii` (`1,067,371`), `stg_online_retail_ii` (`1,033,036`), `invoice_count` (`86`), `ASP` (`£1.748885`).
- **Safe Remediation & Oracle:** Pre-aggregate/deduplicate the lookup relation to 1 row per key and add a `unique` test.

### `F11` — Over-filtering and unintended row loss
- **Label:** `OVER_FILTERING_ROW_LOSS` | **Mode:** `PATCH_CANDIDATE` | **Severity:** `HIGH`
- **Selection (`FULL_SLICE`):** All `226,636` canonical `VALID_SALE` lines with `customer_id IS NULL` (`1,003,134` total - `776,498` non-NULL = `226,636`) excluded by `AND customer_id IS NOT NULL` in `int_online_retail_ii__invoice_metrics.sql`.
- **Root Cause & Evidence:** Intermediate `VALID_SALE` line sum drops `1,003,134 -> 776,498` while staging retains `1,003,134` `VALID_SALE` rows; understates gross/net sales, invoice count, line count, and gross quantity on guest-checkout days.
- **Unaffected:** `raw.online_retail_ii` (`1,067,371`), `stg_online_retail_ii__source_audit` (`1,067,371`), `stg_online_retail_ii` (`1,033,036`), Group 1 NULLs.
- **Safe Remediation & Oracle:** Remove the erroneous `customer_id IS NOT NULL` filter in `int_online_retail_ii__invoice_metrics.sql` and confirm staging-to-mart delta = `0`.

### `F12` — InvoiceDate shift or parsing regression
- **Label:** `EVENT_DATE_SHIFT_REGRESSION` | **Mode:** `PATCH_CANDIDATE` | **Severity:** `HIGH`
- **Selection (`FULL_SLICE`):** All `2,179` canonical rows on `2011-10-12` shifted `+1` day (`(invoice_date + interval '1 day')::date`) onto `2011-10-13`.
- **Root Cause & Evidence:** `2011-10-12` becomes `MISSING_BATCH` (`missing_expected_trading_days_count` `0 -> 1`), `2011-10-13` absorbs `£30,762.880`, and `2,179` rows have `event_date <> invoice_date::date`.
- **Unaffected:** Raw/canonical row counts and 739-day cumulative gross sales (`£19,641,408.820`).
- **Safe Remediation & Oracle:** Restore `invoice_date::date as event_date` in `stg_online_retail_ii__source_audit.sql`; never invent a timezone for naive source timestamps.

### `F13` — Classification precedence regression
- **Label:** `CLASSIFICATION_PRECEDENCE_REGRESSION` | **Mode:** `PATCH_CANDIDATE` | **Severity:** `MEDIUM`
- **Selection (`FULL_SLICE`):** All `3,393` non-C negative-quantity, zero-price `INVENTORY_ADJUSTMENT` rows in canonical staging.
- **Root Cause & Evidence:** Evaluating `ZERO_PRICE_LINE` (`price = 0`) ahead of Step 4 (`INVENTORY_ADJUSTMENT`) moves all `3,393` write-offs into `ZERO_PRICE_LINE` (`INVENTORY_ADJUSTMENT: 3,393 -> 0`; `ZERO_PRICE_LINE: 2,563 -> 5,956`), triggering Group 4 `misclassified_writeoffs = 3,393`.
- **Unaffected:** Raw/canonical totals (`1,067,371` / `1,033,036`) and all 8 business KPIs.
- **Safe Remediation & Oracle:** Restore Step 4 strictly before Step 6 in `stg_online_retail_ii.sql`.

### `F14` — Delayed ingestion and freshness regression
- **Label:** `DELAYED_INGESTION_FRESHNESS` | **Mode:** `ESCALATE_UPSTREAM` | **Severity:** `MEDIUM`
- **Selection (`FULL_SLICE`):** `2011-10-12` (`2,179` rows) replayed with `expected_arrival_utc = '2011-10-13T02:00:00Z'`, `sla_threshold_hours = 4.00`, and `simulated_ingested_at_utc = '2011-10-13T18:00:00Z'` (`ingestion_delay_hours = 16.00`) while preserving original `invoice_date`.
- **Root Cause & Evidence:** Simulated delivery delay breaches the `4.00h` SLA while historical `invoice_date` event timestamps remain intact; clearly separated from static workbook metadata.
- **Unaffected:** Groups 1–7 and post-arrival `2011-10-12` KPIs (`£30,762.880`).
- **Safe Remediation & Oracle:** Report operational SLA breach and escalate delivery delay without altering event timestamps.

---

## 2. Legitimate-Behaviour Control Scenarios (`C01`–`C05`)

All five controls have `remediation_mode = NO_ACTION_EXPECTED`, `severity = LOW`, and `isolation_requirement.mutates_production_or_clean_dev = false`:
- **`C01` (`LEGITIMATE_EXPECTED_MISSINGNESS`):** `243,007` raw (`22.77%`) / `235,151` canonical (`22.76%`) `customer_id` NULLs with `0` mixed-null invoices.
- **`C02` (`LEGITIMATE_NEGATIVE_QUANTITIES`):** `17,913` `CANCELLATION_RETURN` + `3,393` `INVENTORY_ADJUSTMENT` rows (`0` priced non-C write-offs, `0` mixed-sign invoices).
- **`C03` (`LEGITIMATE_REPEATED_TRANSACTION_LINES`):** `11,162` original `(invoice, stock_code)` pairs / `11,612` extra lines (`22,774` rows), plus `11,165` / `11,615` normalized diagnostic, with `0` exact 8-column duplicates.
- **`C04` (`LEGITIMATE_CALENDAR_CLOSURE_AND_SPECIAL_SATURDAY`):** `135` closed days (`104` Saturdays + `17` statutory bank holidays + `14` inferred closures) with `NULL` KPIs, plus `2009-12-05` special Saturday (`£9,803.050`).
- **`C05` (`LEGITIMATE_PARTIAL_BOUNDARY_DAY`):** `2011-12-09` (`is_partial_boundary_day = true`, `is_full_day_comparable = false`, `£198,094.640` gross sales preserved).

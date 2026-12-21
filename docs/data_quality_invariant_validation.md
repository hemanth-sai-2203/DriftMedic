# DriftMedic — Data Quality Invariant Validation Report (Phase 8)

**Environment:** Neon PostgreSQL 18.7 (`dev` branch `br-muddy-flower-bi2kleeb`, database `driftmedic_dev`)  
**dbt Version:** dbt Core `1.9.11` / `dbt-postgres 1.9.1`  
**Source Snapshot SHA-256:** `bcbe73b35f5b7babf197fb0cb983a11f5d9ff929078d4aa53d171b1f2df2e980`

---

## 1. Pre-Test Metric Definition Audits

### A. Group 3 — Repeated `(Invoice, StockCode)` Key Audit
- **Original key `(invoice, stock_code)`** in `staging.stg_online_retail_ii`: `11,162` repeated pairs, `11,612` extra lines, `22,774` total participating lines (matching `is_repeated_invoice_stock = true` = `22,774`), `10,967` differing-quantity pairs, `929` differing-price pairs.
- **Normalized key `(invoice_normalized, stock_code_normalized)`** in `staging.stg_online_retail_ii`: `11,165` repeated pairs, `11,615` extra lines, `22,780` total participating lines, `10,970` differing-quantity pairs, `932` differing-price pairs (matching Phase 2 profiling / `docs/dataset_contract.md`).
- **Resolution:** Retained original `(invoice, stock_code)` as the primary Group 3 metric (aligned with `stg_online_retail_ii.is_repeated_invoice_stock`), and preserved normalized `(invoice_normalized, stock_code_normalized)` as clearly labelled diagnostic metrics.

### B. Group 1 — NULL vs. Blank-String Audit
- Audited `invoice`, `stock_code`, `description`, `customer_id`, and `country` in both `raw.online_retail_ii` and `staging.stg_online_retail_ii`.
- Found **0** empty strings (`''`) and **0** whitespace-only strings (`btrim(col) = ''`) across all 5 columns in both layers.
- Added `raw_text_blank_or_whitespace_count` (`0`, `HARD_INVARIANT`) so blank/whitespace checks never double-count SQL `NULL`s (`raw description = 4,382`, `raw customer_id = 243,007`, `canonical description = 4,275`, `canonical customer_id = 235,151`).

### C. Group 2 — Duplicate & Overlap Audit
- Verified `1,067,371 = 22,523 (Sheet 1 overlap superseded) + 11,812 (exact duplicates removed) + 1,033,036 (canonical)`.
- Verified within-sheet exact duplicates: `6,865` in `Year 2009-2010` and `5,268` in `Year 2010-2011`, with the `321` shared Dec 1–9 overlap duplicates never double-counted.

### D. Group 7 — Raw Schema Catalog Audit
- Verified all `13` columns of `raw.online_retail_ii` in `information_schema.columns` for exact `ordinal_position`, `column_name`, `data_type`, `is_nullable`, `numeric_precision` (`14`), `numeric_scale` (`3`), `is_identity` (`YES` on `raw_record_id`), and `identity_generation` (`ALWAYS`).

---

## 2. Invariant Test Inventory (`analytics/dbt/tests/data_quality/`)

All 10 singular SQL tests derive their assertions independently from `raw`, `ops`, `staging`, `marts`, and `information_schema.columns`. Fixed-snapshot empirical counts are explicitly gated by `source_sha256 = 'bcbe73b35f5b7babf197fb0cb983a11f5d9ff929078d4aa53d171b1f2df2e980'`, while structural/business invariants execute unconditionally:

1. `assert_dq_group1_completeness_invariants.sql`
2. `assert_dq_group2_duplicate_invariants.sql`
3. `assert_dq_group3_repeated_pair_invariants.sql`
4. `assert_dq_group4_quantity_invariants.sql`
5. `assert_dq_group5_price_invariants.sql`
6. `assert_dq_group6_date_and_id_invariants.sql`
7. `assert_dq_group7_schema_and_invoice_invariants.sql`
8. `assert_dq_group8_volume_and_batch_invariants.sql`
9. `assert_dq_group9_freshness_deferred_contract.sql`
10. `assert_dq_baseline_model_consistency.sql`

---

## 3. dbt Execution Results

- `dbt parse --no-send-anonymous-usage-stats`: exited `0`.
- `dbt compile --no-send-anonymous-usage-stats`: exited `0` (`Found 9 models, 143 data tests, 4 seeds, 3 sources, 479 macros`).
- `dbt run --select int_online_retail_ii__dq_baseline --no-send-anonymous-usage-stats`: exited `0`, `1 of 1 OK created sql table model intermediate.int_online_retail_ii__dq_baseline [SELECT 66 in 20.78s]`, `PASS=1 WARN=0 ERROR=0 SKIP=0 TOTAL=1`.
- `dbt test --select tests/data_quality --no-send-anonymous-usage-stats`: exited `0`, **`PASS=10 WARN=0 ERROR=0 SKIP=0 TOTAL=10`** in `21.43s`.
- `dbt test --no-send-anonymous-usage-stats` (full 143-test suite): all 143 tests executed (`PASS`, `0` failures/errors/warnings), with the known Windows dbt `1.9.11` post-run shutdown hang occurring after test 143 logged `PASS`.

---

## 4. Independent PostgreSQL Verification

Direct queries against `driftmedic_dev` confirmed:
- `intermediate.int_online_retail_ii__dq_baseline`: `66` rows, `66` distinct `(metric_group, metric_name, measurement_scope, source_batch_id)` keys (`52 BASELINE_MATCH`, `13 INFORMATIONAL`, `1 DEFERRED`, `0 BASELINE_DEVIATION`).
- Existing warehouse relations remain unchanged: `raw.online_retail_ii` (`1,067,371`), `staging.stg_online_retail_ii__source_audit` (`1,067,371`), `staging.stg_online_retail_ii` (`1,033,036`), `marts.dim_trading_calendar` (`739`), `marts.fct_daily_retail_kpis` (`739`, `SUM(gross_merchandise_sales) = 19641408.820`).

---

## 5. Outstanding Limitations
- Group 9 (`simulated_event_to_ingestion_lag_hours`) remains `DEFERRED` until simulated batch-replay infrastructure is built.
- Fixed-snapshot empirical counts apply strictly to workbook SHA-256 `bcbe73b35f5b7babf197fb0cb983a11f5d9ff929078d4aa53d171b1f2df2e980`.

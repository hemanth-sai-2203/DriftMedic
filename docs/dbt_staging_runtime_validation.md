# DriftMedic — dbt Staging Runtime Validation Report

## 1. Runtime Environment

- **Neon Project ID:** `solitary-sound-80302801`
- **Neon Branch:** `dev` (`br-muddy-flower-bi2kleeb`)
- **Database:** `driftmedic_dev` (direct, unpooled endpoint; SSL `require`)
- **PostgreSQL Version:** `18.7 (fc890652)`
- **dbt Core / Adapter:** `dbt=1.9.11`, `postgres=1.9.1` (`analytics/dbt/.venv/`)
- **Target Profile:** `dev` (schema `public` default; custom `generate_schema_name` places staging seeds and models in `staging`)

## 2. Raw Warehouse Pre-Check (Read-Only)

Verified prior to dbt execution:

| Relation | Verified State |
|---|---|
| `ops.ingestion_batches` | 1 batch (`online_retail_ii_raw_bcbe73b35f5b`), `extraction_status = 'SUCCEEDED'`, `load_status = 'LOADED'`, `expected_total_rows = 1,067,371`, `extracted_total_rows = 1,067,371`, `loaded_total_rows = 1,067,371`, `overall_reconciliation_passed = TRUE` |
| `ops.ingestion_batch_files` | 2 files: `Year 2009-2010` (`525,461` rows, `reconciliation_passed = TRUE`) and `Year 2010-2011` (`541,910` rows, `reconciliation_passed = TRUE`) |
| `raw.online_retail_ii` | `1,067,371` total rows (`525,461` + `541,910`), with `22,523` Dec 1–9, 2010 overlap rows preserved in each sheet |

## 3. Seed Consistency & `dbt seed` Results

1. **YAML/CSV Consistency Check (`analytics/dbt/generate_classification_seeds.py --check`):**
   - Result: `CHECK_PASSED: no drift`

2. **`dbt seed` Execution (`PASS=3 WARN=0 ERROR=0 SKIP=0 TOTAL=3` in `3.87s`):**

| Seed Table (`staging`) | Row Count | Key Text Identifier Verification |
|---|---:|---|
| `staging.stockcode_classification_rules` | 21 | `match_value` typed as `text`; `'22016'` and `'23444'` preserved as strings |
| `staging.stockcode_invoice_exceptions` | 2 | `invoice`, `paired_context_invoice`, `stock_code` typed as `text`; `'C496350'`, `'C556445'`, `'556444'` preserved as strings |
| `staging.stockcode_classification_meta` | 10 | `meta_key`, `meta_value` typed as `text` |

## 4. Staging Model Execution (`dbt run --select stg_online_retail_ii__source_audit stg_online_retail_ii`)

Result: `PASS=2 WARN=0 ERROR=0 SKIP=0 TOTAL=2` in `37.07s`

| Model | Schema | Materialization | Build Result |
|---|---|---|---|
| `stg_online_retail_ii__source_audit` | `staging` | `view` | `CREATE VIEW in 0.97s` |
| `stg_online_retail_ii` | `staging` | `table` | `SELECT 1033036 in 29.85s` |

## 5. Independent Row & Duplicate Reconciliation

Queried directly against `driftmedic_dev`:

| Reconciliation Stage | Row Count |
|---|---:|
| Raw records (`raw.online_retail_ii` & `stg_online_retail_ii__source_audit`) | 1,067,371 |
| Superseded Dec 1–9, 2010 overlap rows (`SUPERSEDED_BY_SHEET_AUTHORITY`) | 22,523 |
| Authoritative rows before deduplication (`AUTHORITATIVE`) | 1,044,848 |
| Exact duplicates removed (`AUTHORITATIVE` & `is_exact_duplicate = TRUE`) | 11,812 |
| Canonical staging records (`staging.stg_online_retail_ii`) | 1,033,036 |

Additional integrity checks on `staging.stg_online_retail_ii`:
- Non-authoritative rows in canonical staging: `0`
- Exact duplicates in canonical staging: `0`
- Unresolved source authority rows in audit view: `0`
- Rows missing provenance (`raw_record_id`, `batch_id`, `source_sheet`, `source_row_number`): `0`
- Preserved NULL `customer_id` rows: `235,151`
- Preserved NULL `description` rows: `4,275`

## 6. Seven-Class Classification Distribution (`staging.stg_online_retail_ii`)

| `record_class` | Row Count |
|---|---:|
| `VALID_SALE` | 1,003,134 |
| `CANCELLATION_RETURN` | 17,913 |
| `NON_MERCHANDISE_FEE` | 4,263 |
| `INVENTORY_ADJUSTMENT` | 3,393 |
| `ZERO_PRICE_LINE` | 2,563 |
| `ACCOUNTING_ADJUSTMENT` | 1,620 |
| `ANOMALOUS_RECORD` | 150 |
| **Total** | **1,033,036** |

### Classification Status & Edge-Case Verification
- `(classification_status, stockcode_status)`:
  - `('CONFIRMED', 'CONFIRMED')`: `1,032,855`
  - `('UNRESOLVED', 'UNRESOLVED')`: `179`
  - `('UNKNOWN', 'UNKNOWN')`: `2`
- `22016`: `3` rows → `NON_MERCHANDISE_FEE` (`CONFIRMED`)
- `23444`: `81` rows → `NON_MERCHANDISE_FEE` (`CONFIRMED`)
- `C496350` (`M`, `qty=1`, `price=373.570`): `ACCOUNTING_ADJUSTMENT` / `MANUAL_ENTRY_SIGN_ANOMALY` (`flag: is_c_prefix_positive_qty`)
- `C556445` (`M`, `qty=-1`, `price=38970.000`): `ACCOUNTING_ADJUSTMENT` / `MANUAL_ADJUSTMENT` (`flag: is_documented_clerical_reversal_note`)
- Non-C, non-A negative-quantity, zero-price rows: `3,393` → `INVENTORY_ADJUSTMENT`

## 7. `dbt test` Results

- **Total tests:** `73`
- **Passed:** `73`
- **Failed:** `0`
- **Errors:** `0`
- **Skipped:** `0`

All 73 schema, relationship, uniqueness, not-null, accepted-values, and custom data tests (covering source authority, 8-column raw exact deduplication, 7-class mutual exclusivity and exhaustiveness, unresolved/unknown StockCode exclusion from `VALID_SALE`, non-C negative-quantity zero-price inventory adjustments, repeated `(Invoice, StockCode)` preservation, and YAML/seed consistency) passed on the first run without any model, seed, or test modifications.

## 8. Defects Discovered & Remaining Known Limitations

- **Defects discovered:** None in the dbt models, seeds, or tests. (Note: the `dbt test` CLI process hung after logging `73 of 73 PASS`, likely on post-run shutdown/telemetry, after all 73 SQL test queries had already completed and passed.)
- **Remaining known limitations:**
  - `179` `UNRESOLVED` rows (`149` `DCGS*`, `27` `PADS` / `SP1002` / etc.) and `2` `UNKNOWN` rows (`C3`, `GIFT`) remain explicitly flagged and excluded from `VALID_SALE` per `docs/dataset_contract.md`.
  - Intermediate models, analytical marts, and business KPI calculations are not yet implemented (next phase).

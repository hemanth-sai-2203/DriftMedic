# DriftMedic — PostgreSQL Warehouse Design (Phase 4)

**Status:** Design & DDL prepared — database not provisioned or loaded yet  
**Companion DDL:** [001_warehouse_schema.sql](../infrastructure/postgres/001_warehouse_schema.sql)  
**Authoritative dataset contract:** [dataset_contract.md](dataset_contract.md)  
**Phase 3 manifest inspected:** `data/processed/raw/online_retail_ii/manifest.json` (`batch_id = online_retail_ii_raw_bcbe73b35f5b`)  
**Scope:** Appropriate for ~1.07M source rows on local PostgreSQL or Neon (ordinary tables; no partitioning, no distributed warehouse infrastructure).

---

## 1. Architecture & Schema Responsibilities

Five minimal PostgreSQL schemas separate operational metadata, immutable raw storage, and future dbt transformation layers:

| Schema | Owner / Writer | Responsibility | Tables Created in Phase 4 |
| --- | --- | --- | --- |
| `ops` | Loader | Ingestion batch/file provenance, checksums, and load reconciliation | `ops.ingestion_batches`, `ops.ingestion_batch_files` |
| `raw` | Loader (append-only) | Immutable, source-faithful Online Retail II records from both worksheets | `raw.online_retail_ii` |
| `staging` | dbt Core (future) | Normalization, sheet authority, exact deduplication, 7-class classification, `dim_trading_calendar` | *None (reserved)* |
| `intermediate` | dbt Core (future) | Reusable invoice-level aggregations, line revenue math, DQ/reconciliation helper models | *None (reserved)* |
| `marts` | dbt Core (future) | Eight approved business KPIs, nine DQ metric outputs, non-merchandise/accounting/inventory ledgers | *None (reserved)* |

*(Application state — incidents, approvals, audit logs, and LangGraph checkpoints — is intentionally excluded from these warehouse schemas and belongs in a separate `app` schema or separate database so dbt rebuilds and Neon branch verification never touch application state.)*

---

## 2. Entity Relationship Diagram (`ops` & `raw`)

Consistent with [001_warehouse_schema.sql](../infrastructure/postgres/001_warehouse_schema.sql):

```mermaid
erDiagram
    INGESTION_BATCHES ||--|{ INGESTION_BATCH_FILES : "contains extracted sheet files"
    INGESTION_BATCH_FILES ||--o{ ONLINE_RETAIL_II : "loads raw rows (batch_id, source_sheet)"

    INGESTION_BATCHES {
        text batch_id PK
        text source_filename
        text source_path
        bigint source_size_bytes
        char_64 source_sha256
        bigint expected_total_rows
        bigint extracted_total_rows
        integer total_empty_physical_rows
        text ingestion_script
        text ingestion_version
        text output_format
        text compression
        timestamptz extracted_at_utc
        text extraction_status
        boolean source_integrity_passed
        boolean header_validation_passed
        boolean overall_reconciliation_passed
        boolean deduplication_applied
        boolean overlap_removed
        boolean normalization_applied
        boolean classification_applied
        text load_status
        bigint loaded_total_rows
        timestamptz loaded_at_utc
    }

    INGESTION_BATCH_FILES {
        bigint batch_file_id PK
        text batch_id FK
        text source_sheet UK
        text output_filename UK
        text output_path
        bigint output_size_bytes
        char_64 output_sha256
        bigint expected_rows
        bigint extracted_rows
        integer empty_physical_rows
        integer first_source_row_number
        integer last_source_row_number
        boolean header_validation_passed
        boolean reconciliation_passed
        bigint loaded_rows
        timestamptz loaded_at_utc
    }

    ONLINE_RETAIL_II {
        bigint raw_record_id PK
        text batch_id FK
        text source_sheet FK
        integer source_row_number UK
        text invoice
        text stock_code
        text description
        integer quantity
        timestamp invoice_date
        numeric_14_3 price
        text customer_id
        text country
        timestamptz loaded_at_utc
    }
```

*(Note: `UNIQUE` keys in `INGESTION_BATCH_FILES` are composite: `(batch_id, source_sheet)` and `(batch_id, output_filename)`. The `UNIQUE` key in `ONLINE_RETAIL_II` is composite: `(batch_id, source_sheet, source_row_number)`.)*

---

## 3. Data-Flow & Lineage Diagram

```mermaid
flowchart LR
    XLSX["data/raw/online_retail_II.xlsx<br/>(Immutable UCI 502 workbook)"]
    P3["Phase 3 Extraction<br/>year_2009_2010.jsonl.gz (525,461)<br/>year_2010_2011.jsonl.gz (541,910)<br/>manifest.json"]
    OPS["ops.ingestion_batches<br/>ops.ingestion_batch_files"]
    RAW["raw.online_retail_ii<br/>(1,067,371 rows; overlap & dups intact)<br/>raw_record_id + batch_id + sheet + row#"]
    STG["dbt staging<br/>Sheet authority (2010-12-01)<br/>Exact 8-col dedup (1,033,036)<br/>Normalization + 7 classes + dim_trading_calendar"]
    INT["dbt intermediate<br/>Invoice-level totals<br/>Line revenue (NUMERIC 18,3)<br/>DQ & reconciliation helpers"]
    MRT["dbt marts<br/>8 Core Business KPIs<br/>9 DQ Metric Groups<br/>Non-merch / Audit Ledgers"]

    XLSX --> P3
    P3 -->|"manifest metadata"| OPS
    P3 -->|"COPY raw rows verbatim"| RAW
    OPS -.->|"FK (batch_id, source_sheet)"| RAW
    RAW -->|"lineage via raw_record_id"| STG
    STG --> INT
    INT --> MRT
```

**Lineage & reconciliation flow:**
- **Phase 3 → `ops` & `raw`:** Zero filtering, zero deduplication, zero overlap removal, zero normalization. All `1,067,371` rows land intact (`525,461` + `541,910`), retaining the `22,523` identical Dec 1–9, 2010 rows in both sheets.
- **`raw` → `staging`:** Every staged row carries `raw_record_id`, `batch_id`, `source_sheet`, and `source_row_number` (plus removed duplicates preserved in an audit model/table with `duplicate_reason`), proving exact reconciliation: `1,067,371 = 22,523 (overlap_removed) + 11,812 (within_dataset_exact_duplicates_removed) + 1,033,036 (staged_deduplicated_rows)`.
- **`staging` → `intermediate` → `marts`:** Daily/invoice aggregates stay traceable back to `batch_id` and `event_date`, with detail drill-down straight to `raw_record_id`.

---

## 4. Operational Metadata Design (`ops`) & Manifest Mapping

**Design choice — two tables instead of one:** A single extraction batch covers one source workbook and *N* extracted worksheet files (`2` for Online Retail II). Splitting `ops.ingestion_batches` (1 row/batch) and `ops.ingestion_batch_files` (1 row/file) is the simplest 3NF design avoiding duplicated batch columns or JSON arrays while enabling a composite FK `(batch_id, source_sheet)` from `raw.online_retail_ii`.

### Exact Mapping to Phase 3 `manifest.json`

| `manifest.json` Key | Target Column | Table |
| --- | --- | --- |
| `extraction.batch_id` | `batch_id` | `ops.ingestion_batches` |
| `source.filename` | `source_filename` | `ops.ingestion_batches` |
| `source.path` | `source_path` | `ops.ingestion_batches` |
| `source.size_bytes` | `source_size_bytes` | `ops.ingestion_batches` |
| `source.sha256` | `source_sha256` | `ops.ingestion_batches` |
| `source.expected_total_rows` | `expected_total_rows` | `ops.ingestion_batches` |
| `validation.total_extracted_rows` | `extracted_total_rows` | `ops.ingestion_batches` |
| `validation.total_empty_physical_rows` | `total_empty_physical_rows` | `ops.ingestion_batches` |
| `extraction.script` | `ingestion_script` | `ops.ingestion_batches` |
| `extraction.ingestion_version` | `ingestion_version` | `ops.ingestion_batches` |
| `extraction.output_format` | `output_format` | `ops.ingestion_batches` |
| `extraction.compression` | `compression` | `ops.ingestion_batches` |
| `extraction.extracted_at_utc` | `extracted_at_utc` | `ops.ingestion_batches` |
| `extraction.status` | `extraction_status` | `ops.ingestion_batches` |
| `validation.source_integrity_passed` | `source_integrity_passed` | `ops.ingestion_batches` |
| `validation.header_validation_passed` | `header_validation_passed` | `ops.ingestion_batches` |
| `validation.overall_reconciliation_passed` | `overall_reconciliation_passed` | `ops.ingestion_batches` |
| `extraction.deduplication_applied` | `deduplication_applied` (`CHECK = FALSE`) | `ops.ingestion_batches` |
| `extraction.overlap_removed` | `overlap_removed` (`CHECK = FALSE`) | `ops.ingestion_batches` |
| `extraction.normalization_applied` | `normalization_applied` (`CHECK = FALSE`) | `ops.ingestion_batches` |
| `extraction.classification_applied` | `classification_applied` (`CHECK = FALSE`) | `ops.ingestion_batches` |
| `validation.sheets[].sheet_name` | `source_sheet` | `ops.ingestion_batch_files` |
| `validation.sheets[].output_filename` | `output_filename` | `ops.ingestion_batch_files` |
| `validation.sheets[].output_path` | `output_path` | `ops.ingestion_batch_files` |
| `validation.sheets[].output_size_bytes` | `output_size_bytes` | `ops.ingestion_batch_files` |
| `validation.sheets[].output_sha256` | `output_sha256` | `ops.ingestion_batch_files` |
| `validation.sheets[].expected_rows` | `expected_rows` | `ops.ingestion_batch_files` |
| `validation.sheets[].extracted_rows` | `extracted_rows` | `ops.ingestion_batch_files` |
| `validation.sheets[].empty_physical_rows` | `empty_physical_rows` | `ops.ingestion_batch_files` |
| `validation.sheets[].first_source_row_number` | `first_source_row_number` | `ops.ingestion_batch_files` |
| `validation.sheets[].last_source_row_number` | `last_source_row_number` | `ops.ingestion_batch_files` |
| `validation.sheets[].header_validation_passed` | `header_validation_passed` | `ops.ingestion_batch_files` |
| `validation.sheets[].reconciliation_passed` | `reconciliation_passed` | `ops.ingestion_batch_files` |

**Loader-populated lifecycle columns (explicitly NOT from `manifest.json`):**
- `ops.ingestion_batches`: `load_status`, `loaded_total_rows`, `loaded_at_utc`
- `ops.ingestion_batch_files`: `loaded_rows`, `loaded_at_utc`

**Manifest keys intentionally NOT duplicated in relational columns** (remain authoritative in `manifest.json` on disk):
- `source.worksheet_names`, `source.expected_rows_by_sheet` → represented relationally as rows in `ops.ingestion_batch_files`.
- `source.headers`, `extraction.provenance_fields`, `extraction.output_dir`, `extraction.output_files` → static contract / directory metadata.
- `validation.sheets[].empty_physical_row_numbers_sample` → empty list (`0` empty physical rows in UCI ID 502); inspectable in `manifest.json` if a future file contains empty rows.

---

## 5. Raw Table Data Dictionary & Type Mappings (`raw.online_retail_ii`)

All 10 JSONL record keys map 1-to-1 to columns in `raw.online_retail_ii`, plus `raw_record_id`, `batch_id`, and `loaded_at_utc`:

| JSONL Key (Source Field) | PostgreSQL Column | PostgreSQL Type | Nullable | Conversion / Fidelity Rule |
| --- | --- | --- | --- | --- |
| *(generated)* | `raw_record_id` | `BIGINT GENERATED ALWAYS AS IDENTITY` | `NOT NULL` | Stable surrogate PK |
| *(from manifest)* | `batch_id` | `TEXT` | `NOT NULL` | Owning extraction batch (`online_retail_ii_raw_bcbe73b35f5b`) |
| `_source_sheet` | `source_sheet` | `TEXT` | `NOT NULL` | Exact worksheet name (`'Year 2009-2010'`, `'Year 2010-2011'`) |
| `_source_row_number` | `source_row_number` | `INTEGER` | `NOT NULL` | 1-indexed Excel row (`CHECK >= 2`; row 1 is header) |
| `Invoice` | `invoice` | `TEXT` | `NULL` | JSON int/str → integer string without `.0`; preserves `C`/`A` prefixes |
| `StockCode` | `stock_code` | `TEXT` | `NULL` | JSON int/str → text string; preserves case & whitespace (`'m'`, `'47503J '`) |
| `Description` | `description` | `TEXT` | `NULL` | JSON str/int → verbatim text; preserves whitespace & `NULL`s (`4,382` raw) |
| `Quantity` | `quantity` | `INTEGER` | `NULL` | Exact integer (`−80,995`..`+80,995`); no sign/zero check in raw |
| `InvoiceDate` | `invoice_date` | `TIMESTAMP WITHOUT TIME ZONE` | `NULL` | ISO-8601 naive timestamp; no timezone invented |
| `Price` | `price` | `NUMERIC(14, 3)` | `NULL` | Exact decimal (no `FLOAT`/`DOUBLE`); preserves all `18` `0.001` rows; no sign/zero check in raw |
| `Customer ID` | `customer_id` | `TEXT` | `NULL` | JSON int → 5-digit text string (never float `17850.0`); preserves `243,007` raw `NULL`s |
| `Country` | `country` | `TEXT` | `NULL` | Verbatim country string (no remapping) |
| *(load-time clock)* | `loaded_at_utc` | `TIMESTAMPTZ` | `NOT NULL` | PostgreSQL insert time (`DEFAULT NOW()`); distinct from `invoice_date` & `extracted_at_utc` |

- **Why all 8 source columns are nullable in `raw`:** Per contract, `raw` must accept and preserve missing/anomalous source records verbatim (e.g., `4,382` null `Description`s, `243,007` null `Customer ID`s, and future Fault Lab NULL-key injections) rather than rejecting rows before DQ monitoring runs.
- **Why no `JSONB` `raw_payload` column:** Every source value is stored losslessly in typed scalar columns (`TEXT` preserves whitespace/case/digits verbatim; `NUMERIC(14,3)` preserves exact `0.001` decimals; `TIMESTAMP` preserves exact minute precision). A redundant `JSONB` column would roughly double heap size and slow bulk load with no practical fidelity benefit, because the immutable `.jsonl.gz` files + SHA-256 hashes already retain exact original JSON cell types (e.g., whether `Invoice` was JSON `int` vs `str`).
- **Contract note vs. `dataset_contract.md`:** `dataset_contract.md` proposes `VARCHAR(16)`/`VARCHAR(32)`/`VARCHAR(64)` for *normalized/typed staging* identifiers; `raw` deliberately uses `TEXT` (identical storage engine representation in PostgreSQL, zero artificial length-truncation risk if future fault scenarios inject oversized values).

---

## 6. Keys, Constraints & Index Strategy

### Keys & Constraints
- **`ops.ingestion_batches`:** PK `batch_id`; `CHECK` constraints enforce positive file size, 64-char lowercase hex SHA-256, non-negative counts, valid status enums, raw-contract flags (`FALSE`), and extracted-vs-expected reconciliation.
- **`ops.ingestion_batch_files`:** Surrogate PK `batch_file_id`; FK `batch_id → ops.ingestion_batches (batch_id) ON DELETE RESTRICT`; composite unique keys `(batch_id, source_sheet)` and `(batch_id, output_filename)`; `CHECK` constraints enforce row-bound coherence and reconciliation.
- **`raw.online_retail_ii`:**
  - Surrogate PK: `raw_record_id`.
  - Composite FK: `(batch_id, source_sheet) → ops.ingestion_batch_files (batch_id, source_sheet) ON DELETE RESTRICT` (blocks orphan raw rows and accidental parent deletion).
  - **Source-position uniqueness:** `UNIQUE (batch_id, source_sheet, source_row_number)`.
    - Prevents double-loading the same Excel row inside a batch.
    - **Preserves** identical duplicate business rows within a sheet (different `source_row_number`).
    - **Preserves** all `22,523` identical Dec 1–9, 2010 overlap rows across sheets (different `source_sheet`).

### Indexes (Conservative — 4 Secondary Indexes Only)

| Index | Columns / Predicate | Expected Query Workload | Build / Maintenance Cost |
| --- | --- | --- | --- |
| *(auto — PK)* | `(raw_record_id)` | Lineage joins back to `raw`, point lookups | Built with PK; low |
| *(auto — UNIQUE)* | `(batch_id, source_sheet, source_row_number)` | Idempotent load guard, sheet/batch counts | Required for correctness |
| `idx_raw_or2_invoice_date` | `(invoice_date)` | Overlap filtering (`>= 2010-12-01`), daily volume checks, date-window triage | Moderate B-tree (~22–30 MB); avoids full seq scan on 1.07M rows |
| `idx_raw_or2_invoice` | `(invoice)` | Incident triage by invoice ID (`C556445`, `556444`, `C496350`), invoice consistency audits | Moderate B-tree |
| `idx_raw_or2_stock_code` | `(stock_code)` | SKU-level inspection, drift checks, `StockCode` case/override audits | Moderate B-tree |
| `idx_raw_or2_customer_id` | `(customer_id) WHERE customer_id IS NOT NULL` | Customer-scoped triage; **partial predicate skips 22.8% NULLs** (~243k rows) | ~23% smaller & faster than full B-tree |

- **No table partitioning:** At `1,067,371` rows (~120–180 MB heap), ordinary tables fit easily in memory, and partitioning would complicate PK/UNIQUE keys (which require the partition key in PostgreSQL) and Neon/dbt operations with zero performance benefit.
- **No index on `description` or `country`:** Low selectivity (`country` is 91.8% UK) or free-text; not justified in `raw`.

---

## 7. Immutability Enforcement

Naming a schema `raw` does **not** make it immutable. Enforcement requires three layers:

1. **PostgreSQL role-based access control (primary control — see commented blueprint in DDL):**
   - `driftmedic_loader`: `INSERT`/`SELECT` on `raw.online_retail_ii`; `INSERT`/`SELECT` + column-scoped `UPDATE` on loader status columns in `ops.*`; **no `UPDATE`/`DELETE`/`TRUNCATE` on `raw`**.
   - `driftmedic_dbt`: `SELECT` only on `ops.*` and `raw.*`; write access restricted to `staging`, `intermediate`, `marts`.
   - `driftmedic_mcp_ro`: `SELECT` only everywhere (defense-in-depth behind SQLGlot AST validation).
2. **Application / loader discipline:** Use `ON CONFLICT (batch_id, source_sheet, source_row_number) DO NOTHING` (or pre-check `ops.ingestion_batches.load_status = 'LOADED'` and exact row count) so reruns never mutate committed rows.
3. **Optional DB trigger guard (not enabled yet):** A `BEFORE UPDATE OR DELETE` trigger raising an exception on `raw.online_retail_ii` can block accidental owner/app mistakes, though table owners/superusers can still alter triggers — so RBAC + checksum reconciliation remain primary.

---

## 8. Future dbt Layer Boundaries

| dbt Layer / Schema | Contract Responsibilities | Key Outputs |
| --- | --- | --- |
| `staging` | Apply `Year 2010-2011` authority (`>= 2010-12-01`), exact 8-column dedup (preserve removed rows in audit model), preserve `*_raw` + add `*_norm`, apply [stockcode_classification.yaml](../analytics/config/stockcode_classification.yaml) and 7-class precedence (`INVENTORY_ADJUSTMENT` before `ZERO_PRICE_LINE`), flag repeated `(Invoice, StockCode)` pairs, seed `dim_trading_calendar` (`739` days, `2009-12-05` special Saturday, `2011-12-09` partial boundary). | `stg_online_retail_ii`, `stg_duplicates_audit`, `dim_trading_calendar` |
| `intermediate` | Reusable business calculations (`line_revenue NUMERIC(18,3)`), invoice-level totals (`inv_rev`) before averaging, DQ rate/consistency checks, non-merchandise/accounting/inventory ledger prep. | `int_valid_sales`, `int_returns`, `int_invoice_totals`, `int_dq_checks` |
| `marts` | Surface the **8 core business KPIs** (zero-denominator `NULL` safe, `is_full_day_comparable` flag), **9 DQ metric outputs**, and separate audit ledgers. | `fct_daily_sales_kpis`, `fct_daily_dq_metrics`, `fct_non_merchandise_ledger` |

---

## 9. Bulk Loading Considerations (for Phase 5)

- Stream `year_2009_2010.jsonl.gz` and `year_2010_2011.jsonl.gz` into PostgreSQL using `COPY ... FROM STDIN` (CSV/text pipe inside a Python loader transaction) rather than row-by-row `INSERT`s.
- Keep `batch_id` insertion and row loading transactional per file: mark `ops.ingestion_batches.load_status = 'LOADING'`, load each sheet file updating `ops.ingestion_batch_files.loaded_rows`, verify `COUNT(*) = expected_rows` per sheet and `1,067,371` total, then set `load_status = 'LOADED'`.
- For initial empty load, creating the 4 secondary indexes **after** `COPY` reduces write amplification; for incremental/rerun safety, keep `uq_raw_or2_source_position`.

---

## 10. Risks, Trade-Offs & Deferred Decisions

- **Typed raw columns vs. malformed Fault Lab strings:** Typing `quantity` (`INTEGER`), `price` (`NUMERIC(14,3)`), and `invoice_date` (`TIMESTAMP`) ensures clean storage for valid-typed UCI 502 records, but a future Fault Lab injecting literal text like `'BAD_PRICE'` or `'2026-99-99'` into raw would raise a PostgreSQL cast error (an explicit pipeline failure). Decision deferred to Fault Lab design: either let type-coercion errors fail the load visibly as intended explicit failures, or add a separate `ops.raw_load_rejects` table.
- **No JSONB payload:** Saves ~50% storage and load speed; exact JSON scalar types (`int` vs `str` IDs) remain preserved in the immutable `.jsonl.gz` archive.
- **Deferred to later phases:**
  - PostgreSQL / Docker Desktop installation and Neon project/branch provisioning.
  - Role creation & password management (blueprint only in DDL).
  - Alembic migration setup & `app` schema (incidents, approvals, checkpoints).
  - Exact simulated replay schema (`etl_batch_log` / `sim_now` for DQ Metric Group 9 freshness).
  - `staging`, `intermediate`, and `marts` dbt project, models, and tests.
  - Runtime DDL execution test (no PostgreSQL server or SQL parser installed in this environment).

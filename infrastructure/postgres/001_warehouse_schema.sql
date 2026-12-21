-- DriftMedic — Phase 4: PostgreSQL Warehouse Schema DDL (Design Artifact Only)
-- Source contract : docs/dataset_contract.md
-- Design document : docs/postgres_warehouse_design.md
-- Target engine   : PostgreSQL 14+ / Neon (uses standard SQL; no extensions required)
--
-- Idempotency notes:
--   - CREATE SCHEMA IF NOT EXISTS, CREATE TABLE IF NOT EXISTS, CREATE INDEX IF NOT EXISTS,
--     and COMMENT ON ... are natively idempotent in PostgreSQL.
--   - Table constraints are declared inline inside CREATE TABLE IF NOT EXISTS rather than
--     via unsupported ALTER TABLE ... ADD CONSTRAINT IF NOT EXISTS syntax.
--   - Future schema evolution must be handled via versioned migrations (e.g., Alembic).
--   - No tables are created for dbt-managed schemas (staging, intermediate, marts).
--   - Do NOT execute against production or Neon until Phase 5 provisioning is approved.

-- ============================================================================
-- 1. Schema Namespaces
-- ============================================================================

CREATE SCHEMA IF NOT EXISTS ops;
CREATE SCHEMA IF NOT EXISTS raw;
CREATE SCHEMA IF NOT EXISTS staging;
CREATE SCHEMA IF NOT EXISTS intermediate;
CREATE SCHEMA IF NOT EXISTS marts;

COMMENT ON SCHEMA ops IS 'Operational ingestion metadata, batch/file provenance, and load reconciliation.';
COMMENT ON SCHEMA raw IS 'Immutable source-faithful raw warehouse records; never transformed by dbt.';
COMMENT ON SCHEMA staging IS 'Reserved for future dbt staging models (normalization, overlap resolution, deduplication, 7-class classification).';
COMMENT ON SCHEMA intermediate IS 'Reserved for future dbt intermediate models (reusable invoice/line logic and calculations).';
COMMENT ON SCHEMA marts IS 'Reserved for future dbt analytical marts (8 approved business KPIs, 9 DQ metric outputs, audit ledgers).';

-- ============================================================================
-- 2. Operational Metadata Layer (ops)
--    Maps directly to Phase 3 manifest.json (data/processed/raw/online_retail_ii/manifest.json).
--    Loader-populated columns (load_status, loaded_at_utc, loaded_*_rows) track DB loading
--    separately from extraction metadata produced in Phase 3.
-- ============================================================================

CREATE TABLE IF NOT EXISTS ops.ingestion_batches (
    batch_id                      TEXT        PRIMARY KEY,
    source_filename               TEXT        NOT NULL,
    source_path                   TEXT        NOT NULL,
    source_size_bytes             BIGINT      NOT NULL,
    source_sha256                 CHAR(64)    NOT NULL,
    expected_total_rows           BIGINT      NOT NULL,
    extracted_total_rows          BIGINT      NOT NULL,
    total_empty_physical_rows     INTEGER     NOT NULL DEFAULT 0,
    ingestion_script              TEXT        NOT NULL,
    ingestion_version             TEXT        NOT NULL,
    output_format                 TEXT        NOT NULL,
    compression                   TEXT        NOT NULL,
    extracted_at_utc              TIMESTAMPTZ NOT NULL,
    extraction_status             TEXT        NOT NULL,
    source_integrity_passed       BOOLEAN     NOT NULL,
    header_validation_passed      BOOLEAN     NOT NULL,
    overall_reconciliation_passed BOOLEAN     NOT NULL,
    deduplication_applied         BOOLEAN     NOT NULL,
    overlap_removed               BOOLEAN     NOT NULL,
    normalization_applied         BOOLEAN     NOT NULL,
    classification_applied        BOOLEAN     NOT NULL,
    -- Loader-managed lifecycle fields (not present in Phase 3 manifest.json)
    load_status                   TEXT        NOT NULL DEFAULT 'PENDING',
    loaded_total_rows             BIGINT,
    loaded_at_utc                 TIMESTAMPTZ,

    CONSTRAINT chk_ingestion_batches_size_pos
        CHECK (source_size_bytes > 0),
    CONSTRAINT chk_ingestion_batches_sha256_hex
        CHECK (source_sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT chk_ingestion_batches_counts_nonneg
        CHECK (
            expected_total_rows >= 0
            AND extracted_total_rows >= 0
            AND total_empty_physical_rows >= 0
        ),
    CONSTRAINT chk_ingestion_batches_extraction_status
        CHECK (extraction_status IN ('SUCCEEDED', 'FAILED')),
    CONSTRAINT chk_ingestion_batches_load_status
        CHECK (load_status IN ('PENDING', 'LOADING', 'LOADED', 'FAILED')),
    CONSTRAINT chk_ingestion_batches_loaded_rows_nonneg
        CHECK (loaded_total_rows IS NULL OR loaded_total_rows >= 0),
    CONSTRAINT chk_ingestion_batches_raw_contract_flags
        CHECK (
            deduplication_applied = FALSE
            AND overlap_removed = FALSE
            AND normalization_applied = FALSE
            AND classification_applied = FALSE
        ),
    CONSTRAINT chk_ingestion_batches_reconciles
        CHECK (
            NOT overall_reconciliation_passed
            OR extracted_total_rows = expected_total_rows
        )
);

COMMENT ON TABLE ops.ingestion_batches IS 'One row per verified Phase 3 source extraction batch (maps to manifest.json source/extraction/validation blocks).';
COMMENT ON COLUMN ops.ingestion_batches.batch_id IS 'Stable deterministic batch key derived from source SHA-256 (manifest: extraction.batch_id).';
COMMENT ON COLUMN ops.ingestion_batches.source_sha256 IS 'Lowercase hex SHA-256 fingerprint of the original source workbook (manifest: source.sha256).';
COMMENT ON COLUMN ops.ingestion_batches.extracted_at_utc IS 'UTC timestamp when Phase 3 wrote the JSONL.GZ files; distinct from loaded_at_utc and event invoice_date.';
COMMENT ON COLUMN ops.ingestion_batches.loaded_at_utc IS 'UTC timestamp when the batch finished loading into raw.online_retail_ii (loader-populated; not in manifest.json).';

CREATE TABLE IF NOT EXISTS ops.ingestion_batch_files (
    batch_file_id            BIGINT      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    batch_id                 TEXT        NOT NULL,
    source_sheet             TEXT        NOT NULL,
    output_filename          TEXT        NOT NULL,
    output_path              TEXT        NOT NULL,
    output_size_bytes        BIGINT      NOT NULL,
    output_sha256            CHAR(64)    NOT NULL,
    expected_rows            BIGINT      NOT NULL,
    extracted_rows           BIGINT      NOT NULL,
    empty_physical_rows      INTEGER     NOT NULL DEFAULT 0,
    first_source_row_number  INTEGER,
    last_source_row_number   INTEGER,
    header_validation_passed BOOLEAN     NOT NULL,
    reconciliation_passed    BOOLEAN     NOT NULL,
    -- Loader-managed lifecycle fields (not present in Phase 3 manifest.json)
    loaded_rows              BIGINT,
    loaded_at_utc            TIMESTAMPTZ,

    CONSTRAINT fk_batch_files_batch
        FOREIGN KEY (batch_id)
        REFERENCES ops.ingestion_batches (batch_id)
        ON DELETE RESTRICT,
    CONSTRAINT uq_batch_files_batch_sheet
        UNIQUE (batch_id, source_sheet),
    CONSTRAINT uq_batch_files_batch_filename
        UNIQUE (batch_id, output_filename),
    CONSTRAINT chk_batch_files_size_nonneg
        CHECK (output_size_bytes >= 0),
    CONSTRAINT chk_batch_files_sha256_hex
        CHECK (output_sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT chk_batch_files_counts_nonneg
        CHECK (
            expected_rows >= 0
            AND extracted_rows >= 0
            AND empty_physical_rows >= 0
        ),
    CONSTRAINT chk_batch_files_loaded_rows_nonneg
        CHECK (loaded_rows IS NULL OR loaded_rows >= 0),
    CONSTRAINT chk_batch_files_row_bounds
        CHECK (
            (extracted_rows = 0 AND first_source_row_number IS NULL AND last_source_row_number IS NULL)
            OR (
                extracted_rows > 0
                AND first_source_row_number >= 2
                AND last_source_row_number >= first_source_row_number
            )
        ),
    CONSTRAINT chk_batch_files_reconciles
        CHECK (NOT reconciliation_passed OR extracted_rows = expected_rows)
);

COMMENT ON TABLE ops.ingestion_batch_files IS 'One row per extracted worksheet file inside a batch (maps to manifest.json validation.sheets[]).';
COMMENT ON COLUMN ops.ingestion_batch_files.source_sheet IS 'Exact Excel worksheet name (e.g., ''Year 2009-2010'', ''Year 2010-2011'').';
COMMENT ON COLUMN ops.ingestion_batch_files.output_sha256 IS 'Lowercase hex SHA-256 checksum of the extracted .jsonl.gz file (manifest: validation.sheets[].output_sha256).';

-- ============================================================================
-- 3. Raw Source Layer (raw)
--    Stores every source record from both worksheets verbatim — including
--    duplicates, case/whitespace quirks, and the 22,523-row Dec 2010 overlap.
--    Zero business rules, non-null source checks, or classifications applied here.
-- ============================================================================

CREATE TABLE IF NOT EXISTS raw.online_retail_ii (
    raw_record_id      BIGINT                      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    batch_id           TEXT                        NOT NULL,
    source_sheet       TEXT                        NOT NULL,
    source_row_number  INTEGER                     NOT NULL,
    -- Eight original UCI Online Retail II source columns (verbatim; nullable in raw)
    invoice            TEXT,
    stock_code         TEXT,
    description        TEXT,
    quantity           INTEGER,
    invoice_date       TIMESTAMP WITHOUT TIME ZONE,
    price              NUMERIC(14, 3),
    customer_id        TEXT,
    country            TEXT,
    -- Warehouse load timestamp (distinct from source event invoice_date and extracted_at_utc)
    loaded_at_utc      TIMESTAMPTZ                 NOT NULL DEFAULT NOW(),

    CONSTRAINT fk_raw_or2_batch_file
        FOREIGN KEY (batch_id, source_sheet)
        REFERENCES ops.ingestion_batch_files (batch_id, source_sheet)
        ON DELETE RESTRICT,
    CONSTRAINT uq_raw_or2_source_position
        UNIQUE (batch_id, source_sheet, source_row_number),
    CONSTRAINT chk_raw_or2_source_row_number_ge_2
        CHECK (source_row_number >= 2)
);

COMMENT ON TABLE raw.online_retail_ii IS 'Immutable source-faithful records loaded from Phase 3 JSONL.GZ files (expected 1,067,371 rows for batch online_retail_ii_raw_bcbe73b35f5b).';
COMMENT ON COLUMN raw.online_retail_ii.raw_record_id IS 'Stable warehouse surrogate primary key.';
COMMENT ON COLUMN raw.online_retail_ii.batch_id IS 'Owning Phase 3 extraction batch identifier.';
COMMENT ON COLUMN raw.online_retail_ii.source_sheet IS 'Provenance _source_sheet (exact Excel worksheet name).';
COMMENT ON COLUMN raw.online_retail_ii.source_row_number IS 'Provenance _source_row_number (1-indexed Excel row; row 1 is header).';
COMMENT ON COLUMN raw.online_retail_ii.invoice IS 'Source field Invoice (identifier; Excel numeric ints cast to text string preserving C/A prefixes).';
COMMENT ON COLUMN raw.online_retail_ii.stock_code IS 'Source field StockCode (identifier; preserves original case and whitespace).';
COMMENT ON COLUMN raw.online_retail_ii.description IS 'Source field Description (verbatim text; raw Excel ints stored as text strings; preserves whitespace and NULLs).';
COMMENT ON COLUMN raw.online_retail_ii.quantity IS 'Source field Quantity (no sign/zero business rules enforced in raw).';
COMMENT ON COLUMN raw.online_retail_ii.invoice_date IS 'Source field InvoiceDate (naive timestamp; source defines no timezone; minute precision).';
COMMENT ON COLUMN raw.online_retail_ii.price IS 'Source field Price in GBP (exact NUMERIC(14,3) preserves 0.001 values; no sign/zero rule in raw).';
COMMENT ON COLUMN raw.online_retail_ii.customer_id IS 'Source field Customer ID (identifier; Excel ints cast to 5-digit text string; preserves NULLs).';
COMMENT ON COLUMN raw.online_retail_ii.country IS 'Source field Country (verbatim label; no remapping in raw).';
COMMENT ON COLUMN raw.online_retail_ii.loaded_at_utc IS 'UTC timestamp when row was inserted into PostgreSQL; not source event time.';

-- ============================================================================
-- 4. Conservative Secondary Indexes on raw.online_retail_ii
--    Recommended build order for initial bulk load: load via COPY first,
--    then create these secondary indexes to minimize load overhead.
-- ============================================================================

CREATE INDEX IF NOT EXISTS idx_raw_or2_invoice_date
    ON raw.online_retail_ii (invoice_date);

CREATE INDEX IF NOT EXISTS idx_raw_or2_invoice
    ON raw.online_retail_ii (invoice);

CREATE INDEX IF NOT EXISTS idx_raw_or2_stock_code
    ON raw.online_retail_ii (stock_code);

CREATE INDEX IF NOT EXISTS idx_raw_or2_customer_id
    ON raw.online_retail_ii (customer_id)
    WHERE customer_id IS NOT NULL;

-- ============================================================================
-- 5. Operational Role Blueprint (Reference Only — Provision in Phase 5)
--    Actual immutability depends on least-privilege roles, NOT schema naming.
--    Adjust role names and execute during database provisioning:
--
--    -- Loader role: insert-only into raw; insert + load-status update on ops
--    GRANT USAGE ON SCHEMA ops, raw TO driftmedic_loader;
--    GRANT SELECT, INSERT ON ops.ingestion_batches, ops.ingestion_batch_files TO driftmedic_loader;
--    GRANT UPDATE (load_status, loaded_total_rows, loaded_at_utc) ON ops.ingestion_batches TO driftmedic_loader;
--    GRANT UPDATE (loaded_rows, loaded_at_utc) ON ops.ingestion_batch_files TO driftmedic_loader;
--    GRANT SELECT, INSERT ON raw.online_retail_ii TO driftmedic_loader;
--
--    -- dbt transformation role: read-only on ops/raw; manages staging/intermediate/marts
--    GRANT USAGE ON SCHEMA ops, raw TO driftmedic_dbt;
--    GRANT SELECT ON ops.ingestion_batches, ops.ingestion_batch_files, raw.online_retail_ii TO driftmedic_dbt;
--    GRANT ALL ON SCHEMA staging, intermediate, marts TO driftmedic_dbt;
--
--    -- MCP read-only diagnostic role: SELECT only, zero write privileges
--    GRANT USAGE ON SCHEMA ops, raw, staging, intermediate, marts TO driftmedic_mcp_ro;
--    GRANT SELECT ON ALL TABLES IN SCHEMA ops, raw, staging, intermediate, marts TO driftmedic_mcp_ro;
-- ============================================================================

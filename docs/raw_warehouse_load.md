# DriftMedic — PostgreSQL Raw Bulk Loader Design & Runbook

**Loader script:** [load_online_retail_ii.py](../analytics/load_online_retail_ii.py)  
**Unit tests:** [test_load_online_retail_ii.py](../tests/test_load_online_retail_ii.py)  
**Target database:** `driftmedic_dev` on Neon branch `dev` (`br-muddy-flower-bi2kleeb`, project `solitary-sound-80302801`, region `aws-ap-southeast-1`)

> **Security notice:** No credentials, hostnames, passwords, or connection strings are stored in this document.

---

## 1. Architecture & Bulk-Loading Strategy

The loader transfers both Phase 3 extracts (`year_2009_2010.jsonl.gz`: `525,461` rows; `year_2010_2011.jsonl.gz`: `541,910` rows; total `1,067,371`) into `raw.online_retail_ii` and records provenance in `ops.ingestion_batches` and `ops.ingestion_batch_files`.

1. **Identity & safety gate:** Rejects any DB other than `driftmedic_dev`, any pooled `-pooler` host, any `sslmode != require`, and any host mismatch against a fresh `neon connection-string dev --database-name driftmedic_dev`.
2. **Pre-load source verification:** Checks workbook SHA-256 (`bcbe73b35f5b7babf197fb0cb983a11f5d9ff929078d4aa53d171b1f2df2e980`), manifest flags (`deduplication_applied=false`, etc.), file byte sizes, file SHA-256 checksums, gzip EOF readability, JSON validity, exact 10-key schema, and provenance values.
3. **Single-transaction streaming `COPY`:** Inserts `ops.ingestion_batches` (`load_status='LOADING'`) and both `ops.ingestion_batch_files` rows, streams each `.jsonl.gz` via `_GzipJsonlToCopyStream` into an `ON COMMIT DROP` temp table using `COPY ... FROM STDIN WITH (FORMAT csv, NULL '\N')`, inserts into `raw.online_retail_ii`, updates loaded counts/timestamps, and commits **only** after all checks succeed. Any failure triggers `ROLLBACK` of metadata and raw rows together.

---

## 2. Exact Type-Conversion Rules

| Source Field | Target Column | PostgreSQL Type | Rule |
| --- | --- | --- | --- |
| `Invoice` | `invoice` | `TEXT` | Preserves strings verbatim; converts exact ints without `.0`; rejects floats/bools |
| `StockCode` | `stock_code` | `TEXT` | Preserves original case and whitespace (`'m'`, `'47503J '`) |
| `Description` | `description` | `TEXT` | Preserves whitespace, NULLs, and stringified Excel ints |
| `Quantity` | `quantity` | `INTEGER` | Int or NULL only; rejects bool/float/out-of-range |
| `InvoiceDate` | `invoice_date` | `TIMESTAMP WITHOUT TIME ZONE` | ISO-8601 naive only; rejects timezone-aware timestamps |
| `Price` | `price` | `NUMERIC(14,3)` | Parsed via `json.loads(..., parse_float=Decimal)`; zero binary float; rejects >3 decimals |
| `Customer ID` | `customer_id` | `TEXT` | Exact int → 5-digit text or NULL; rejects floats/bools |
| `Country` | `country` | `TEXT` | Verbatim string or NULL |
| `_source_sheet` | `source_sheet` | `TEXT` | Must match manifest sheet name |
| `_source_row_number` | `source_row_number` | `INTEGER` | `>= 2` |

`raw_record_id` is identity-generated and `loaded_at_utc` uses the DDL default `NOW()`, kept distinct from `extracted_at_utc` and `invoice_date`.

---

## 3. Idempotency & Reconciliation

- **Already valid (`SKIPPED_ALREADY_VALID`):** If `batch_id` exists with `load_status='LOADED'` and matches workbook hash, file checksums/sizes, per-sheet counts, row-number bounds, and total count, the loader exits without modifying any row.
- **Incomplete or mismatched:** Fails closed with details and never deletes existing raw rows.
- **Post-load reconciliation:** Verifies per-sheet counts (`525,461` / `541,910` / `1,067,371`), contiguous row ranges (`2..525,462` / `2..541,911`), Dec 1–9, 2010 overlap (`22,523` in each sheet), within-sheet exact duplicates (`6,865` / `5,268`), and a **streaming server-side cursor comparison** of all 8 original fields for every row.

---

## 4. Commands

```powershell
# Run unit tests (no DB required)
python -m unittest discover -s tests -v

# Execute bulk load into Neon dev / driftmedic_dev
analytics\dbt\.venv\Scripts\python.exe analytics\load_online_retail_ii.py

# Re-run to verify idempotent SKIPPED_ALREADY_VALID
analytics\dbt\.venv\Scripts\python.exe analytics\load_online_retail_ii.py
```

---

## 5. Known Limitations

- The Neon `dev` compute hostname must resolve via the local system DNS resolver. When blocked by a restricted network DNS resolver (`getaddrinfo failed`), the loader stops cleanly before writing anything.
- Requires direct unpooled connectivity with `sslmode=require`.

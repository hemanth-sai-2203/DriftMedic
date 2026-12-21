# DriftMedic — Neon Development Environment

**Status:** Active development database provisioned & Phase 4 DDL deployed (empty; no raw data loaded yet)  
**Companion DDL:** [001_warehouse_schema.sql](../infrastructure/postgres/001_warehouse_schema.sql)  
**dbt design:** [dbt_staging_design.md](dbt_staging_design.md)

> **Security notice:** No connection strings, hostnames, usernames, passwords, API keys, or MCP authorization headers are stored in this document or in any tracked file.

---

## 1. Existing Neon Project & Branch Topology

| Property | Value |
| --- | --- |
| **Organization ID** | `org-wandering-cherry-51755051` |
| **Project ID** | `solitary-sound-80302801` (`driftmedic`) |
| **Region** | `aws-ap-southeast-1` (AWS Asia Pacific — Singapore) |
| **PostgreSQL Version** | `18.7` (Neon managed) |
| **Default / Production Branch** | `production` (`br-icy-shape-birw1my5`, `default=true`, `neondb` only — **untouched**, `public` schema, `0` tables) |
| **Development Branch** | `dev` (`br-muddy-flower-bi2kleeb`, `parent_id=br-icy-shape-birw1my5`, `default=false`, `primary=false`) |
| **Development Database** | `driftmedic_dev` (owner: `neondb_owner`, created on `dev` only; default `neondb` preserved) |

---

## 2. How the Local Environment Selects `dev`

- `.neon` (gitignored) pins this repository to:
  - `projectId`: `solitary-sound-80302801`
  - `orgId`: `org-wandering-cherry-51755051`
  - `branch`: `dev`
- Switch or inspect via Neon CLI (`9.22.2`):
  - `neon branches list --project-id solitary-sound-80302801`
  - `neon databases list --project-id solitary-sound-80302801 --branch dev`
  - `neon checkout dev` *(note: `neon checkout` pulls Neon env vars into `.env.local` — back up `.env.local` first and ensure `DBT_POSTGRES_*` still point to the `dev` unpooled endpoint and `driftmedic_dev`.)*
- `.env.local` (gitignored) holds the 5 Neon CLI variables plus the 8 DriftMedic dbt variables targeting the **direct, unpooled** `dev` endpoint and `driftmedic_dev`:
  - `DBT_TARGET=dev`
  - `DBT_POSTGRES_HOST` *(direct unpooled `dev` compute endpoint — no `-pooler`)*
  - `DBT_POSTGRES_PORT=5432`
  - `DBT_POSTGRES_DB=driftmedic_dev`
  - `DBT_POSTGRES_USER`
  - `DBT_POSTGRES_PASSWORD`
  - `DBT_POSTGRES_SCHEMA=public`
  - `DBT_POSTGRES_SSLMODE=require`

---

## 3. dbt Profile Setup

- Local profile location: `%USERPROFILE%\.dbt\profiles.yml` (copied verbatim from [profiles.yml.example](../analytics/dbt/profiles.yml.example); uses `env_var()` references exclusively).
- dbt does **not** auto-load `.env.local`. Load `DBT_*` variables into the current shell session (without echoing them) before running dbt commands from `analytics/dbt/.venv/Scripts/dbt.exe`.
- Do not commit `profiles.yml`, `.env.local`, or `.neon`.

---

## 4. DDL Deployment Procedure

Target [001_warehouse_schema.sql](../infrastructure/postgres/001_warehouse_schema.sql) strictly against `dev` / `driftmedic_dev` (never `production`):

1. Verify `current_database() = 'driftmedic_dev'` and confirm the host belongs to branch `dev` (`br-muddy-flower-bi2kleeb`), not `production`.
2. Execute `infrastructure/postgres/001_warehouse_schema.sql` using the direct unpooled connection string (`sslmode=require`).
3. Re-execute the file safely if confirming idempotency (`CREATE SCHEMA IF NOT EXISTS`, `CREATE TABLE IF NOT EXISTS`, `CREATE INDEX IF NOT EXISTS`, `COMMENT ON ...`).

---

## 5. Verified Objects in `driftmedic_dev` (PostgreSQL 18.7)

- **Schemas (`6`):** `ops`, `raw`, `staging`, `intermediate`, `marts`, `public`.
- **Tables (`3`, all empty — `0` rows each):**
  - `ops.ingestion_batches` (`24` columns, PK `batch_id`, status/hash/reconciliation/raw-flag `CHECK` constraints)
  - `ops.ingestion_batch_files` (`16` columns, PK `batch_file_id`, FK `batch_id → ops.ingestion_batches`, unique `(batch_id, source_sheet)` and `(batch_id, output_filename)`)
  - `raw.online_retail_ii` (`13` columns, PK `raw_record_id`, composite FK `(batch_id, source_sheet) → ops.ingestion_batch_files`, unique `(batch_id, source_sheet, source_row_number)`, `CHECK source_row_number >= 2`; all 8 source fields nullable with zero business rules)
- **Verified `raw.online_retail_ii` column types:**
  - `invoice`, `stock_code`, `description`, `customer_id`, `country`: `text`
  - `quantity`: `integer`
  - `invoice_date`: `timestamp without time zone`
  - `price`: `numeric(14,3)`
  - `raw_record_id`: `bigint` identity (`ALWAYS`), `batch_id` / `source_sheet`: `text`, `source_row_number`: `integer`, `loaded_at_utc`: `timestamp with time zone`
- **Verified secondary indexes on `raw.online_retail_ii` (`4`):**
  - `idx_raw_or2_invoice_date` (`btree (invoice_date)`)
  - `idx_raw_or2_invoice` (`btree (invoice)`)
  - `idx_raw_or2_stock_code` (`btree (stock_code)`)
  - `idx_raw_or2_customer_id` (`btree (customer_id) WHERE (customer_id IS NOT NULL)` — partial)
- **No dbt-generated tables exist yet** in `staging`, `intermediate`, or `marts`.

---

## 6. Security & Credential Handling

- `.env`, `.env.*` (except `.env.example`), `.neon`, and `profiles.yml` are gitignored.
- Always fetch direct credentials programmatically into process memory (e.g., `neon connection-string dev --database-name driftmedic_dev`) without echoing them to logs, terminals, or docs.
- Keep `production` untouched as the project's default branch; perform development DDL, bulk loading, and dbt testing on `dev`, and isolated patch verification on temporary copy-on-write Neon branches.
- Optional security hygiene: rotate the `neondb_owner` password in the Neon Console if any CLI command output displaying a connection URI was logged outside your private machine, and revoke/re-scope the account-wide MCP API key minted during initial setup if preferred.

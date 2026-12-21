# DriftMedic — dbt Setup & Staging Models Design (Phase 5)

**Status:** Project, staging models, generated seeds, and tests implemented & offline-validated. **Runtime execution against PostgreSQL has NOT occurred** (no PostgreSQL server or usable `profiles.yml` provisioned yet).  
**Authoritative inputs:** [dataset_contract.md](dataset_contract.md), [stockcode_classification.yaml](../analytics/config/stockcode_classification.yaml), [001_warehouse_schema.sql](../infrastructure/postgres/001_warehouse_schema.sql)

---

## 1. Project Structure

```text
analytics/
├── config/
│   └── stockcode_classification.yaml          # Single source of truth for StockCode rules
└── dbt/
    ├── .venv/                                 # Isolated Python 3.12 venv (gitignored)
    ├── requirements.txt                       # Pinned dbt-core, dbt-postgres, PyYAML
    ├── dbt_project.yml                        # Exact schema config, seed column_types, vars
    ├── profiles.yml.example                   # env_var()-based PostgreSQL/Neon template
    ├── generate_classification_seeds.py       # Deterministic YAML -> CSV seed generator (--check)
    ├── macros/
    │   └── generate_schema_name.sql           # Emits exact schemas (staging/intermediate/marts)
    ├── seeds/
    │   ├── stockcode_classification_rules.csv # Generated from YAML (tracked via .gitignore exception)
    │   ├── stockcode_invoice_exceptions.csv   # Generated from YAML
    │   ├── stockcode_classification_meta.csv  # Generated from YAML (includes yaml_sha256)
    │   └── seeds.yml                          # Seed descriptions and generic tests
    ├── models/
    │   ├── sources.yml                        # Declares raw.online_retail_ii (13 DDL columns)
    │   └── staging/
    │       ├── stg_online_retail_ii__source_audit.sql  # VIEW: full audit of all raw rows
    │       ├── stg_online_retail_ii.sql                # TABLE: canonical + 7-class staging
    │       └── _staging.yml                            # Docs + generic tests
    └── tests/                                 # 10 singular SQL data-quality/invariant tests
```

*(Note: `.gitignore` keeps `*.csv` ignored globally while adding `!analytics/dbt/seeds/*.csv` so the tiny YAML-derived seeds remain version-controlled.)*

---

## 2. Connectivity & Profile Configuration

- Tracked template: [profiles.yml.example](../analytics/dbt/profiles.yml.example) (uses `env_var()` exclusively — zero embedded secrets).
- Place the real working `profiles.yml` at `~/.dbt/profiles.yml` (or point `DBT_PROFILES_DIR` to a local gitignored folder).
- Environment variables documented in [.env.example](../.env.example): `DBT_TARGET`, `DBT_POSTGRES_HOST`, `DBT_POSTGRES_PORT`, `DBT_POSTGRES_DB`, `DBT_POSTGRES_USER`, `DBT_POSTGRES_PASSWORD`, `DBT_POSTGRES_SCHEMA`, `DBT_POSTGRES_SSLMODE` (`prefer` locally, `require` for Neon).
- **Schema-name trade-off:** `macros/generate_schema_name.sql` overrides dbt's default prefixing (`public_staging`/`dev_staging`) so models build inside the exact reserved schemas (`staging`, `intermediate`, `marts`). Environment isolation is therefore achieved via **separate databases or Neon copy-on-write branches**, matching DriftMedic's branch-verification design.

---

## 3. Raw Source Declaration

[sources.yml](../analytics/dbt/models/sources.yml) declares `raw.online_retail_ii` matching [001_warehouse_schema.sql](../infrastructure/postgres/001_warehouse_schema.sql) exactly (all 13 columns: `raw_record_id`, `batch_id`, `source_sheet`, `source_row_number`, `invoice`, `stock_code`, `description`, `quantity`, `invoice_date`, `price`, `customer_id`, `country`, `loaded_at_utc`).

- Nullable source fields carry **no** `not_null` tests in `raw`.
- **No dbt `freshness` block is set on `loaded_at_utc`** — it records warehouse load time, not source event time or simulated batch-replay freshness.

---

## 4. Two-Model Staging Layer & Materializations

| Model | Materialization | Rationale | Row Scope (Approved Snapshot) |
| --- | --- | --- | ---: |
| `stg_online_retail_ii__source_audit` | **`view`** | Avoids duplicating ~1.07M raw rows on disk; provides zero-loss audit view for reconciliation and debugging | `1,067,371` (all raw rows) |
| `stg_online_retail_ii` | **`table`** | Materializes sheet selection, 8-column dedup, policy joins, and 9-step classification once (~1.03M rows) so downstream intermediate/mart runs do not re-scan window functions | `1,033,036` (canonical rows) |

- **No incremental models yet:** At ~1.07M rows, full refresh via `dbt build` is simple, deterministic, and avoids subtle late-arrival/duplicate merge bugs. On full refresh, `staging.stg_online_retail_ii` is rebuilt atomically from `raw.online_retail_ii` + seeds.
- **No extra surrogate key:** `raw_record_id` already provides stable 1-to-1 lineage back to `raw.online_retail_ii`.

### Source Authority & Exact Deduplication (`source_audit`)
- Cutoff driven by `var('sheet_authority_cutoff')` (`2010-12-01 00:00:00`).
  - `Year 2009-2010` + `invoice_date < 2010-12-01` → `AUTHORITATIVE`
  - `Year 2009-2010` + `invoice_date >= 2010-12-01` → `SUPERSEDED_BY_SHEET_AUTHORITY` (`22,523` rows retained in audit, excluded from canonical)
  - `Year 2010-2011` + `invoice_date >= 2010-12-01` → `AUTHORITATIVE`
  - Any `NULL` date, unknown sheet, or `Year 2010-2011` `< 2010-12-01` → `UNRESOLVED_SOURCE_AUTHORITY` (preserved and exposed for review)
- Exact duplicate detection partitions strictly `AUTHORITATIVE` rows by all **8 original raw columns** (never normalized columns; PostgreSQL `PARTITION BY` treats `NULL`s as equal), ordered deterministically by `(batch_id, source_sheet, source_row_number, raw_record_id)`.
- Non-identical repeated `(invoice, stock_code)` pairs are **not** deduplicated; `stg_online_retail_ii` flags them with `is_repeated_invoice_stock` and `repeated_invoice_stock_count`.

### Normalization Policy
- Original raw columns (`invoice`, `stock_code`, `description`, `quantity`, `invoice_date`, `price`, `customer_id`, `country`) remain untouched.
- Added separately: `invoice_normalized` (`UPPER(BTRIM())`), `stock_code_normalized` (`UPPER(BTRIM())` — merges `m`→`M` and `'47503J '`→`'47503J'`), `description_normalized` (trimmed, collapsed whitespace, uppercased), and `event_date` (`invoice_date::DATE`).

---

## 5. YAML-Driven Deterministic Classification

[stockcode_classification.yaml](../analytics/config/stockcode_classification.yaml) remains the single source of truth. [generate_classification_seeds.py](../analytics/dbt/generate_classification_seeds.py) converts it deterministically into 3 tracked CSV seeds (explicitly typed as `text` in `dbt_project.yml` so numeric overrides `23444`/`22016` and `556444` are never cast to integers):

- `stockcode_classification_rules.csv` (`21` rules: `18` `EXACT`, `3` `PREFIX`)
- `stockcode_invoice_exceptions.csv` (`C496350`, `C556445` audit flags)
- `stockcode_classification_meta.csv` (stores `yaml_sha256`, `merchandise_regex`, fallback class/subtype, rule counts)

**Regeneration & drift detection:**
```powershell
python analytics/dbt/generate_classification_seeds.py          # regenerate
python analytics/dbt/generate_classification_seeds.py --check  # fail non-zero on drift
```

**Key SQL safeguards in `stg_online_retail_ii.sql`:**
- Uses PostgreSQL `STARTS_WITH()` for prefix rules so the underscore in `GIFT_0001_` is treated literally (never as a `LIKE` wildcard).
- Applies the exact 9-step precedence from Section 6 of [dataset_contract.md](dataset_contract.md) yielding strictly the **7 approved top-level classes** (`VALID_SALE`, `CANCELLATION_RETURN`, `NON_MERCHANDISE_FEE`, `ACCOUNTING_ADJUSTMENT`, `INVENTORY_ADJUSTMENT`, `ZERO_PRICE_LINE`, `ANOMALOUS_RECORD`), with `record_subtype`, `classification_status`, `classification_reason`, `stockcode_status`, and `is_unknown_stockcode` stored separately.
- Step 4 (non-`C` `quantity < 0` → `INVENTORY_ADJUSTMENT`) runs **before** Step 6 (`ZERO_PRICE_LINE`), keeping all `3,393` non-`C` negative-quantity zero-price write-offs (including `C3` and `GIFT`) out of `ZERO_PRICE_LINE`.
- Unresolved codes (`PADS`, `SP1002`, `DCGS*`) and hidden overrides (`23444`, `22016`) never enter `VALID_SALE`. `C496350` lands in `ACCOUNTING_ADJUSTMENT` (`MANUAL_ENTRY_SIGN_ANOMALY`, `is_c_prefix_positive_qty = true`). `C556445` remains `ACCOUNTING_ADJUSTMENT` with `is_documented_clerical_reversal_note = true` (no heuristic matching to `556444`).
- Expected snapshot counts (`1,067,371` / `22,523` / `1,044,848` / `11,812` / `1,033,036` / `3,393`) live in `dbt_project.yml` `vars:` and are enforced strictly in singular validation tests guarded by `approved_source_batch_id`.

---

## 6. Offline Validation vs. Runtime Validation

| Check | Scope | Command | Requires Live DB? |
| --- | --- | --- | --- |
| Seed generator tests | Python `unittest` (determinism, drift, 61 `NON_STANDARD` coverage, overlaps) | `python -m unittest discover -s tests -v` | No |
| Seed drift gate | Byte-for-byte match vs. YAML | `python analytics/dbt/generate_classification_seeds.py --check` | No |
| Project & SQL parse | YAML, Jinja, `ref()`/`source()` graph | `dbt parse --project-dir analytics/dbt --profiles-dir <dir>` | No (uses dummy env vars for parse only) |
| SQL compile | Renders PostgreSQL SQL under `target/compiled/` | `dbt compile --project-dir analytics/dbt --profiles-dir <dir>` | **Yes** in `dbt-core 1.9.11` (opens DB connection during compile) |
| Connection & warehouse checks | Live Postgres handshake | `dbt debug` | **Yes** |
| Seed, build & data tests | Execute DDL-dependent models & all generic + 10 singular tests | `dbt seed && dbt run && dbt test` (or `dbt build`) | **Yes** |

---

## 7. Prerequisites for Runtime Execution (Next Phase)

1. Provision PostgreSQL (local Docker Desktop or hosted Neon branch) and execute [001_warehouse_schema.sql](../infrastructure/postgres/001_warehouse_schema.sql).
2. Implement the raw DB bulk loader to populate `ops.ingestion_batches`, `ops.ingestion_batch_files`, and `raw.online_retail_ii` from `data/processed/raw/online_retail_ii/` (`1,067,371` rows).
3. Copy `profiles.yml.example` to `~/.dbt/profiles.yml` (or set `DBT_PROFILES_DIR`) and supply real `DBT_POSTGRES_*` environment variables locally.
4. Run `dbt debug`, `dbt seed`, `dbt run`, and `dbt test` to verify exact snapshot reconciliation and finalized per-class row counts (shifting `23444`/`22016` out of earlier provisional counts).

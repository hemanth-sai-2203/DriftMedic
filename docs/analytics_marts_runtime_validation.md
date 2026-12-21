# DriftMedic — Intermediate & Analytical Marts Runtime Validation Report

## 1. Runtime Environment

- **Neon Project ID:** `solitary-sound-80302801`
- **Neon Branch:** `dev` (`br-muddy-flower-bi2kleeb`)
- **Database:** `driftmedic_dev` (direct, unpooled endpoint; PostgreSQL `18.7`)
- **dbt Core / Adapter:** `dbt=1.9.11`, `postgres=1.9.1`

## 2. Phase 6 Preflight Verification

- `dbt parse`: Exit code `0`.
- `dbt test` (fresh preflight run over Phase 6 staging): All `73` of `73` tests logged `PASS` (`0` failures, `0` errors), though the CLI process hung on post-run shutdown when anonymous usage stats were enabled and had to be cancelled. Passing `--no-send-anonymous-usage-stats` in subsequent commands resolved the shutdown hang cleanly (exit code `0`).

## 3. Phase 7 Execution Results

1. **`dbt parse --no-send-anonymous-usage-stats`:** Exit code `0`.
2. **`dbt seed --select trading_calendar_exceptions --no-send-anonymous-usage-stats`:** Exit code `0`, `PASS=1 WARN=0 ERROR=0 SKIP=0 TOTAL=1` (`INSERT 33` into `staging.trading_calendar_exceptions`).
3. **`dbt compile --no-send-anonymous-usage-stats`:** Exit code `0` (`Found 8 models, 133 data tests, 4 seeds, 1 source, 479 macros`, zero unused config warnings).
4. **`dbt run --select intermediate marts --no-send-anonymous-usage-stats`:** Exit code `0`, `PASS=6 WARN=0 ERROR=0 SKIP=0 TOTAL=6` in `22.33s`:
   - `marts.dim_trading_calendar`: `table` (`SELECT 739 in 2.42s`)
   - `intermediate.int_online_retail_ii__daily_returns`: `view` (`CREATE VIEW in 2.42s`)
   - `intermediate.int_online_retail_ii__invoice_metrics`: `table` (`SELECT 39516 in 4.14s`)
   - `intermediate.int_online_retail_ii__daily_sales`: `view` (`CREATE VIEW in 0.89s`)
   - `intermediate.int_online_retail_ii__daily_kpi_components`: `view` (`CREATE VIEW in 0.93s`)
   - `marts.fct_daily_retail_kpis`: `table` (`SELECT 739 in 7.33s`)
5. **`dbt test --select intermediate marts trading_calendar_exceptions --no-send-anonymous-usage-stats`:** Exit code `0`, `PASS=59 WARN=0 ERROR=0 SKIP=0 TOTAL=59` in `31.69s`.

## 4. Independent PostgreSQL Validation

### Model Row Counts
| Relation | Row Count |
|---|---:|
| `staging.trading_calendar_exceptions` | `33` |
| `intermediate.int_online_retail_ii__invoice_metrics` | `39,516` |
| `intermediate.int_online_retail_ii__daily_sales` | `604` |
| `intermediate.int_online_retail_ii__daily_returns` | `598` |
| `intermediate.int_online_retail_ii__daily_kpi_components` | `604` |
| `marts.dim_trading_calendar` | `739` |
| `marts.fct_daily_retail_kpis` | `739` |

### Trading Calendar Breakdown (`marts.dim_trading_calendar`)
| `closure_status` | `closure_verification` | `is_expected_trading_day` | `is_full_day_comparable` | Days |
|---|---|---|---|---:|
| `EXPECTED_TRADING_DAY` | `NONE` | `true` | `true` | `602` |
| `NON_TRADING_SATURDAY` | `NONE` | `false` | `false` | `104` |
| `CONFIRMED_BANK_HOLIDAY` | `STATUTORY_VERIFIED` | `false` | `false` | `17` |
| `INFERRED_HOLIDAY_CLOSURE` | `INFERRED_FROM_DATA` | `false` | `false` | `14` |
| `SPECIAL_TRADING_SATURDAY` | `OBSERVED_EXCEPTION` | `true` | `true` | `1` |
| `PARTIAL_BOUNDARY_DAY` | `OBSERVED_EXCEPTION` | `true` | `false` | `1` |

### Closed-Day & Activity Status Verification (`marts.fct_daily_retail_kpis`)
- `ACTIVE_TRADING_DAY`: `603` days (`0` NULL `gross_merchandise_sales`)
- `CLOSED`: `135` days (`135` NULL `gross_merchandise_sales`)
- `PARTIAL_BOUNDARY_DAY`: `1` day (`0` NULL `gross_merchandise_sales`)

### Special Dates Spot-Check
- **`2009-12-05` (`SPECIAL_TRADING_SATURDAY`, `is_full_day_comparable = true`):** `gross_merchandise_sales = 9803.050`, `net_merchandise_sales = 9803.050`, `invoice_count = 30`, `transaction_line_count = 400`, `gross_quantity_sold = 5119`, `returned_quantity = 0`, `average_invoice_value = 326.768333`, `average_selling_price = 1.915032`.
- **`2011-12-09` (`PARTIAL_BOUNDARY_DAY`, `is_full_day_comparable = false`):** `gross_merchandise_sales = 198094.640`, `net_merchandise_sales = 29530.260`, `invoice_count = 44`, `transaction_line_count = 1611`, `gross_quantity_sold = 93938`, `returned_quantity = 81029`, `average_invoice_value = 4502.150909`, `average_selling_price = 2.108781`.

### Aggregate KPI Totals (Across 604 Active Expected Trading Days)
- `gross_merchandise_sales`: `19,641,408.820`
- `return_value`: `716,410.970`
- `net_merchandise_sales`: `18,924,997.850`
- `invoice_count`: `39,516`
- `transaction_line_count`: `1,003,134` (reconciles 1:1 with `VALID_SALE` in `staging.stg_online_retail_ii`)
- `gross_quantity_sold`: `11,187,694`
- `returned_quantity`: `467,738`
- All financial columns in `intermediate` and `marts` are PostgreSQL `numeric` (`(18, 3)` for totals, `(18, 6)` for AIV and ASP).

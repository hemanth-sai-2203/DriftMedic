# DriftMedic — Intermediate & Analytical Marts Design

## 1. Architecture & Lineage

```text
staging.stg_online_retail_ii (1,033,036 rows)
  ├──► intermediate.int_online_retail_ii__invoice_metrics (table, 39,516 rows)
  │       └──► intermediate.int_online_retail_ii__daily_sales (view, 604 rows)
  ├──► intermediate.int_online_retail_ii__daily_returns (view, 598 rows)
  └──► intermediate.int_online_retail_ii__daily_kpi_components (view, 604 rows)
          └──► marts.fct_daily_retail_kpis (table, 739 rows)
                  ▲
staging.trading_calendar_exceptions (seed, 33 rows)
  └──► marts.dim_trading_calendar (table, 739 rows)
```

## 2. Model Grains & Materializations

| Model | Schema | Materialization | Grain | Justification |
|---|---|---|---|---|
| `int_online_retail_ii__invoice_metrics` | `intermediate` | `table` | 1 row per `VALID_SALE` `invoice_normalized` | Materialized as a table so downstream daily AIV aggregation and singular tests scan 39,516 invoice rows instead of re-aggregating 1,003,134 staging lines. |
| `int_online_retail_ii__daily_sales` | `intermediate` | `view` | 1 row per sales `event_date` | Thin aggregation over the 39,516-row invoice table. |
| `int_online_retail_ii__daily_returns` | `intermediate` | `view` | 1 row per cancellation `event_date` | Thin filtered aggregation over `CANCELLATION_RETURN` rows. |
| `int_online_retail_ii__daily_kpi_components` | `intermediate` | `view` | 1 row per active `event_date` in staging | Combines `daily_sales`, `daily_returns`, and `total_staged_record_count` (all 7 classes) to distinguish `VALID_EMPTY_DAY` from `MISSING_BATCH`. |
| `dim_trading_calendar` | `marts` | `table` | 1 row per calendar `date_day` (739 days) | Stable dimension spine (`2009-12-01`..`2011-12-09`) built from `generate_series` + `trading_calendar_exceptions` seed. |
| `fct_daily_retail_kpis` | `marts` | `table` | 1 row per calendar `date_day` (739 days) | Primary analytical mart serving all 8 daily business KPIs and comparability flags. |

## 3. Business KPI Formulas & Financial Precision

All financial amounts use exact PostgreSQL `NUMERIC` arithmetic (`NUMERIC(18, 3)` for monetary totals, `NUMERIC(18, 6)` for ratios/averages); `FLOAT` / `DOUBLE PRECISION` are never used.

1. **Gross Merchandise Sales (`gross_merchandise_sales`):** $\sum (\text{quantity} \times \text{price})$ over `record_class = 'VALID_SALE'`.
2. **Net Merchandise Sales (`net_merchandise_sales`):** $\text{Gross Merchandise Sales} - \text{Return Value}$, where $\text{Return Value} = \sum |\text{quantity} \times \text{price}|$ over `record_class = 'CANCELLATION_RETURN'`, attributed strictly to the cancellation invoice's own `event_date`.
3. **Invoice Count (`invoice_count`):** Count of distinct `VALID_SALE` invoices (`COUNT(*)` on `int_online_retail_ii__invoice_metrics`).
4. **Transaction-Line Count (`transaction_line_count`):** Count of `VALID_SALE` transaction lines.
5. **Gross Quantity Sold (`gross_quantity_sold`):** $\sum \text{quantity}$ over `VALID_SALE`.
6. **Returned Quantity (`returned_quantity`):** $\sum |\text{quantity}|$ over `CANCELLATION_RETURN`.
7. **Average Invoice Value (`average_invoice_value`):** Mean of invoice-level merchandise revenue (`AVG(invoice_merchandise_revenue)` over `int_online_retail_ii__invoice_metrics`); `NULL` when `invoice_count = 0`.
8. **Average Selling Price (`average_selling_price`):** $\text{Gross Merchandise Sales} \div \text{Gross Quantity Sold}$; `NULL` when `gross_quantity_sold = 0`.

## 4. Trading Calendar & Missing-Day Semantics

Per `docs/dataset_contract.md` Section 9:
- **Span:** `2009-12-01` through `2011-12-09` (`739` days).
- **Special trading Saturday (`2009-12-05`):** Marked `SPECIAL_TRADING_SATURDAY` (`OBSERVED_EXCEPTION`), `is_expected_trading_day = true`, `is_full_day_comparable = true`, preserving its actual sales metrics.
- **Partial dataset-boundary day (`2011-12-09`):** Marked `PARTIAL_BOUNDARY_DAY` (`OBSERVED_EXCEPTION`), `is_expected_trading_day = true`, `is_full_day_comparable = false`, preserving its actual observed KPIs while excluding it from full-day volume-drop baselines.
- **Confirmed UK Bank Holidays (`17` days):** `CONFIRMED_BANK_HOLIDAY` (`STATUTORY_VERIFIED`), `is_expected_trading_day = false`, `is_full_day_comparable = false`.
- **Inferred closures (`14` days):** `INFERRED_HOLIDAY_CLOSURE` (`INFERRED_FROM_DATA`), `is_expected_trading_day = false`, `is_full_day_comparable = false`.
- **Non-trading Saturdays (`104` days):** `NON_TRADING_SATURDAY` (`NONE`), `is_expected_trading_day = false`, `is_full_day_comparable = false`.
- **Closed days & missing batches:** All 8 KPI columns are strictly `NULL` (never `0`). An expected trading day with staged rows but `0` `VALID_SALE` lines is marked `VALID_EMPTY_DAY` (`0` counts, `NULL` ratios).

{{ config(materialized='view') }}

/*
  Intermediate Model D: Daily KPI components combining sales, returns, and source activity.
  Grain: one row per event_date present in staging.stg_online_retail_ii.
  Exposes total_staged_record_count per day so the daily mart can distinguish
  VALID_EMPTY_DAY (batch arrived with 0 VALID_SALE rows) from MISSING_BATCH (0 staged rows).
*/

with daily_source_activity as (
    select
        event_date,
        max(batch_id) as batch_id,
        count(*)::bigint as total_staged_record_count
    from {{ ref('stg_online_retail_ii') }}
    group by event_date
),

daily_sales as (
    select * from {{ ref('int_online_retail_ii__daily_sales') }}
),

daily_returns as (
    select * from {{ ref('int_online_retail_ii__daily_returns') }}
)

select
    act.event_date,
    coalesce(s.batch_id, r.batch_id, act.batch_id) as batch_id,
    act.total_staged_record_count,
    coalesce(s.gross_merchandise_sales, 0::numeric(18, 3))::numeric(18, 3) as gross_merchandise_sales,
    coalesce(r.return_value, 0::numeric(18, 3))::numeric(18, 3) as return_value,
    coalesce(s.invoice_count, 0::bigint)::bigint as invoice_count,
    coalesce(s.transaction_line_count, 0::bigint)::bigint as transaction_line_count,
    coalesce(s.gross_quantity_sold, 0::bigint)::bigint as gross_quantity_sold,
    coalesce(r.returned_quantity, 0::bigint)::bigint as returned_quantity,
    coalesce(r.return_line_count, 0::bigint)::bigint as return_line_count,
    coalesce(r.return_invoice_count, 0::bigint)::bigint as return_invoice_count,
    s.average_invoice_value
from daily_source_activity as act
left join daily_sales as s
    on act.event_date = s.event_date
left join daily_returns as r
    on act.event_date = r.event_date

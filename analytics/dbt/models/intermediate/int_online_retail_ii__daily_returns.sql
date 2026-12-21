{{ config(materialized='view') }}

/*
  Intermediate Model C: Daily merchandise cancellation / return metrics.
  Grain: one row per cancellation event_date.
  Source: staging.stg_online_retail_ii filtered to record_class = 'CANCELLATION_RETURN'.
  Attributed strictly to the cancellation invoice's own event_date (no heuristic sale matching).
*/

with valid_returns as (
    select
        event_date,
        invoice_normalized,
        batch_id,
        abs(quantity)::bigint as abs_quantity,
        abs(quantity::numeric * price)::numeric(18, 3) as abs_line_return_value
    from {{ ref('stg_online_retail_ii') }}
    where record_class = 'CANCELLATION_RETURN'
)

select
    event_date,
    max(batch_id) as batch_id,
    sum(abs_line_return_value)::numeric(18, 3) as return_value,
    sum(abs_quantity)::bigint as returned_quantity,
    count(*)::bigint as return_line_count,
    count(distinct invoice_normalized)::bigint as return_invoice_count
from valid_returns
group by event_date

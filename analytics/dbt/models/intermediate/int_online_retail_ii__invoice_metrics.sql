{{ config(materialized='table') }}

/*
  Intermediate Model A: Invoice-level valid merchandise sales metrics.
  Grain: one row per valid merchandise sales invoice (invoice_normalized).
  Source: staging.stg_online_retail_ii filtered to record_class = 'VALID_SALE'.
  Supports exact invoice-level aggregation prior to computing daily Average Invoice Value (AIV).
*/

with valid_sales as (
    select
        invoice_normalized,
        event_date,
        invoice_date,
        batch_id,
        quantity,
        price,
        (quantity::numeric * price)::numeric(18, 3) as line_merchandise_revenue
    from {{ ref('stg_online_retail_ii') }}
    where record_class = 'VALID_SALE'
)

select
    invoice_normalized,
    min(event_date) as event_date,
    max(batch_id) as batch_id,
    sum(line_merchandise_revenue)::numeric(18, 3) as invoice_merchandise_revenue,
    count(*)::bigint as transaction_line_count,
    sum(quantity)::bigint as gross_quantity_sold,
    min(invoice_date) as first_invoice_timestamp,
    max(invoice_date) as last_invoice_timestamp
from valid_sales
group by invoice_normalized

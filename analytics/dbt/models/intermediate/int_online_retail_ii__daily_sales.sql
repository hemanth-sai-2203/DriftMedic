{{ config(materialized='view') }}

/*
  Intermediate Model B: Daily valid merchandise sales metrics.
  Grain: one row per sales event_date.
  Aggregates from int_online_retail_ii__invoice_metrics so that Average Invoice Value (AIV)
  is strictly computed from invoice-level merchandise revenue totals.
*/

select
    event_date,
    max(batch_id) as batch_id,
    sum(invoice_merchandise_revenue)::numeric(18, 3) as gross_merchandise_sales,
    count(*)::bigint as invoice_count,
    sum(transaction_line_count)::bigint as transaction_line_count,
    sum(gross_quantity_sold)::bigint as gross_quantity_sold,
    case
        when count(*) > 0 then avg(invoice_merchandise_revenue)::numeric(18, 6)
        else null::numeric(18, 6)
    end as average_invoice_value
from {{ ref('int_online_retail_ii__invoice_metrics') }}
group by event_date

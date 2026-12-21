-- Fail if fct_daily_retail_kpis.average_invoice_value diverges from invoice-level AVG(invoice_merchandise_revenue).
with direct_invoice_avg as (
    select
        event_date,
        avg(invoice_merchandise_revenue)::numeric(18, 6) as expected_aiv
    from {{ ref('int_online_retail_ii__invoice_metrics') }}
    group by event_date
)
select
    f.date_day,
    f.average_invoice_value,
    d.expected_aiv
from {{ ref('fct_daily_retail_kpis') }} as f
inner join direct_invoice_avg as d
    on f.date_day = d.event_date
where f.average_invoice_value is distinct from d.expected_aiv

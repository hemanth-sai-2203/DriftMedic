-- Fail if daily net_merchandise_sales does not equal gross_merchandise_sales - return_value.
select
    date_day,
    gross_merchandise_sales,
    return_value,
    net_merchandise_sales
from {{ ref('fct_daily_retail_kpis') }}
where net_merchandise_sales is not null
  and net_merchandise_sales <> (gross_merchandise_sales - return_value)

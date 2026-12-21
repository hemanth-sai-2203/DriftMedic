-- Fail if returned_quantity is ever negative.
select
    date_day,
    returned_quantity
from {{ ref('fct_daily_retail_kpis') }}
where returned_quantity < 0

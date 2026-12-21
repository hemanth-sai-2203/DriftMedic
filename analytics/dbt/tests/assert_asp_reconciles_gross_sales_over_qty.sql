-- Fail if average_selling_price does not equal gross_merchandise_sales / gross_quantity_sold when gross_quantity_sold > 0.
select
    date_day,
    gross_merchandise_sales,
    gross_quantity_sold,
    average_selling_price
from {{ ref('fct_daily_retail_kpis') }}
where gross_quantity_sold > 0
  and average_selling_price is distinct from (gross_merchandise_sales / gross_quantity_sold::numeric)::numeric(18, 6)

-- Fail if any closed day (is_expected_trading_day = false) has non-NULL business KPIs.
select
    date_day,
    closure_status,
    gross_merchandise_sales,
    net_merchandise_sales,
    invoice_count,
    transaction_line_count,
    gross_quantity_sold,
    returned_quantity,
    average_invoice_value,
    average_selling_price
from {{ ref('fct_daily_retail_kpis') }}
where not is_expected_trading_day
  and (
      gross_merchandise_sales is not null
      or net_merchandise_sales is not null
      or invoice_count is not null
      or transaction_line_count is not null
      or gross_quantity_sold is not null
      or returned_quantity is not null
      or average_invoice_value is not null
      or average_selling_price is not null
  )

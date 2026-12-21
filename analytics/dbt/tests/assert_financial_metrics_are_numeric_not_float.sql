-- Fail if any financial metric column in intermediate or marts uses floating-point types instead of numeric.
select
    table_schema,
    table_name,
    column_name,
    data_type
from information_schema.columns
where (table_schema, table_name, column_name) in (
    ('intermediate', 'int_online_retail_ii__invoice_metrics', 'invoice_merchandise_revenue'),
    ('intermediate', 'int_online_retail_ii__daily_sales', 'gross_merchandise_sales'),
    ('intermediate', 'int_online_retail_ii__daily_sales', 'average_invoice_value'),
    ('intermediate', 'int_online_retail_ii__daily_returns', 'return_value'),
    ('marts', 'fct_daily_retail_kpis', 'gross_merchandise_sales'),
    ('marts', 'fct_daily_retail_kpis', 'net_merchandise_sales'),
    ('marts', 'fct_daily_retail_kpis', 'return_value'),
    ('marts', 'fct_daily_retail_kpis', 'average_invoice_value'),
    ('marts', 'fct_daily_retail_kpis', 'average_selling_price')
)
  and data_type <> 'numeric'

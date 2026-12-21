-- Test 8: No unresolved, unknown, or overridden non-merchandise StockCode enters VALID_SALE or CANCELLATION_RETURN.
select
    raw_record_id,
    invoice,
    stock_code,
    stock_code_normalized,
    record_class,
    stockcode_status,
    is_unknown_stockcode
from {{ ref('stg_online_retail_ii') }}
where record_class in ('VALID_SALE', 'CANCELLATION_RETURN')
  and (
      stockcode_status in ('UNRESOLVED', 'UNKNOWN')
      or is_unknown_stockcode = true
      or stock_code_normalized in ('PADS', 'SP1002', 'C3', 'GIFT', '23444', '22016', 'M', 'B', 'D', 'POST', 'DOT', 'C2', 'S')
      or starts_with(stock_code_normalized, 'DCGS')
      or starts_with(stock_code_normalized, 'GIFT_0001_')
      or starts_with(stock_code_normalized, 'TEST')
  )

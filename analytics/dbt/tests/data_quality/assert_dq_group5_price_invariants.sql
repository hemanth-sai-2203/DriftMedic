-- Group 5 Price Invariants (independent of baseline model)
-- Verifies NUMERIC(14,3) preservation, zero-leakage of <=0 prices into VALID_SALE,
-- and approved fixed-snapshot raw price counts.

with snapshot_flag as (
    select exists (
        select 1
        from {{ source('ops_metadata', 'ingestion_batches') }}
        where source_sha256 = 'bcbe73b35f5b7babf197fb0cb983a11f5d9ff929078d4aa53d171b1f2df2e980'
    ) as is_approved_snapshot
),
raw_price as (
    select
        count(*) filter (where price = 0) as raw_zero_price,
        count(*) filter (where price < 0) as raw_neg_price,
        count(*) filter (where price is not null and (price * 100) <> trunc(price * 100)) as raw_three_dec_price
    from {{ source('raw_online_retail_ii', 'online_retail_ii') }}
),
canonical_price as (
    select
        count(*) filter (where record_class = 'VALID_SALE' and price <= 0) as valid_sale_non_pos_price,
        count(*) filter (where price < 0 and left(invoice_normalized, 1) <> 'A') as non_a_neg_price
    from {{ ref('stg_online_retail_ii') }}
),
price_type_check as (
    select count(*) as valid_price_col
    from information_schema.columns
    where table_schema = 'raw'
      and table_name = 'online_retail_ii'
      and column_name = 'price'
      and data_type = 'numeric'
      and numeric_precision = 14
      and numeric_scale = 3
)
select rp.*, cp.*, ptc.valid_price_col
from raw_price rp
cross join canonical_price cp
cross join price_type_check ptc
cross join snapshot_flag sf
where cp.valid_sale_non_pos_price <> 0
   or cp.non_a_neg_price <> 0
   or ptc.valid_price_col <> 1
   or (
       sf.is_approved_snapshot
       and (
           rp.raw_zero_price <> 6202
           or rp.raw_neg_price <> 5
           or rp.raw_three_dec_price <> 18
       )
   )

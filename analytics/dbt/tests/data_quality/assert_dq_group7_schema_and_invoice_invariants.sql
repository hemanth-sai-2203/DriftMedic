-- Group 7 Schema Catalog & Invoice Consistency Invariants (independent of baseline model)
-- Verifies exact 13-column raw schema metadata (name, type, nullability, precision/scale, identity),
-- zero invoice-level consistency violations, and allows multi-country customers.

with snapshot_flag as (
    select exists (
        select 1
        from {{ source('ops_metadata', 'ingestion_batches') }}
        where source_sha256 = 'bcbe73b35f5b7babf197fb0cb983a11f5d9ff929078d4aa53d171b1f2df2e980'
    ) as is_approved_snapshot
),
schema_catalog as (
    select
        count(*) as total_cols,
        count(*) filter (
            where (ordinal_position = 1 and column_name = 'raw_record_id' and data_type = 'bigint' and is_nullable = 'NO' and is_identity = 'YES' and identity_generation = 'ALWAYS')
               or (ordinal_position = 2 and column_name = 'batch_id' and data_type = 'text' and is_nullable = 'NO' and is_identity = 'NO')
               or (ordinal_position = 3 and column_name = 'source_sheet' and data_type = 'text' and is_nullable = 'NO' and is_identity = 'NO')
               or (ordinal_position = 4 and column_name = 'source_row_number' and data_type = 'integer' and is_nullable = 'NO' and is_identity = 'NO')
               or (ordinal_position = 5 and column_name = 'invoice' and data_type = 'text' and is_nullable = 'YES')
               or (ordinal_position = 6 and column_name = 'stock_code' and data_type = 'text' and is_nullable = 'YES')
               or (ordinal_position = 7 and column_name = 'description' and data_type = 'text' and is_nullable = 'YES')
               or (ordinal_position = 8 and column_name = 'quantity' and data_type = 'integer' and is_nullable = 'YES')
               or (ordinal_position = 9 and column_name = 'invoice_date' and data_type = 'timestamp without time zone' and is_nullable = 'YES')
               or (ordinal_position = 10 and column_name = 'price' and data_type = 'numeric' and numeric_precision = 14 and numeric_scale = 3 and is_nullable = 'YES')
               or (ordinal_position = 11 and column_name = 'customer_id' and data_type = 'text' and is_nullable = 'YES')
               or (ordinal_position = 12 and column_name = 'country' and data_type = 'text' and is_nullable = 'YES')
               or (ordinal_position = 13 and column_name = 'loaded_at_utc' and data_type = 'timestamp with time zone' and is_nullable = 'NO')
        ) as valid_cols
    from information_schema.columns
    where table_schema = 'raw'
      and table_name = 'online_retail_ii'
),
invoice_invariants as (
    select
        count(*) filter (where distinct_country > 1) as multi_country_inv,
        count(*) filter (where distinct_cust > 1) as multi_cust_inv,
        count(*) filter (where null_cust > 0 and non_null_cust > 0) as mixed_null_cust_inv,
        count(*) filter (where distinct_date > 1) as multi_date_inv,
        count(*) filter (where pos_qty > 0 and neg_qty > 0) as mixed_sign_inv
    from (
        select
            invoice_normalized,
            count(distinct country) as distinct_country,
            count(distinct customer_id) as distinct_cust,
            count(*) filter (where customer_id is null) as null_cust,
            count(*) filter (where customer_id is not null) as non_null_cust,
            count(distinct event_date) as distinct_date,
            count(*) filter (where quantity > 0) as pos_qty,
            count(*) filter (where quantity < 0) as neg_qty
        from {{ ref('stg_online_retail_ii') }}
        group by invoice_normalized
    ) i
),
customer_countries as (
    select count(*) filter (where distinct_country > 1) as multi_country_custs
    from (
        select customer_id, count(distinct country) as distinct_country
        from {{ ref('stg_online_retail_ii') }}
        where customer_id is not null
        group by customer_id
    ) c
)
select sc.*, ii.*, cc.multi_country_custs
from schema_catalog sc
cross join invoice_invariants ii
cross join customer_countries cc
cross join snapshot_flag sf
where sc.total_cols <> 13
   or sc.valid_cols <> 13
   or ii.multi_country_inv <> 0
   or ii.multi_cust_inv <> 0
   or ii.mixed_null_cust_inv <> 0
   or ii.multi_date_inv <> 0
   or ii.mixed_sign_inv <> 0
   or (sf.is_approved_snapshot and cc.multi_country_custs <> 13)

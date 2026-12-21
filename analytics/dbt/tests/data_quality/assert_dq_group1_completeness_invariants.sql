-- Group 1 Completeness Invariants (independent of baseline model)
-- General invariants apply to all batches; fixed-snapshot counts apply only to
-- workbook SHA-256 bcbe73b35f5b7babf197fb0cb983a11f5d9ff929078d4aa53d171b1f2df2e980.

with snapshot_flag as (
    select exists (
        select 1
        from {{ source('ops_metadata', 'ingestion_batches') }}
        where source_sha256 = 'bcbe73b35f5b7babf197fb0cb983a11f5d9ff929078d4aa53d171b1f2df2e980'
    ) as is_approved_snapshot
),
raw_stats as (
    select
        count(*) filter (where invoice is null) as raw_invoice_nulls,
        count(*) filter (where stock_code is null) as raw_stock_code_nulls,
        count(*) filter (where quantity is null) as raw_quantity_nulls,
        count(*) filter (where invoice_date is null) as raw_invoice_date_nulls,
        count(*) filter (where price is null) as raw_price_nulls,
        count(*) filter (where country is null) as raw_country_nulls,
        count(*) filter (where description is null) as raw_description_nulls,
        count(*) filter (where customer_id is null) as raw_customer_id_nulls,
        count(*) filter (
            where (invoice is not null and btrim(invoice) = '')
               or (stock_code is not null and btrim(stock_code) = '')
               or (description is not null and btrim(description) = '')
               or (customer_id is not null and btrim(customer_id) = '')
               or (country is not null and btrim(country) = '')
        ) as raw_blank_strings
    from {{ source('raw_online_retail_ii', 'online_retail_ii') }}
),
canonical_stats as (
    select
        count(*) filter (where invoice is null or stock_code is null or quantity is null or invoice_date is null or price is null or country is null) as canonical_req_nulls,
        count(*) filter (where description is null) as canonical_description_nulls,
        count(*) filter (where customer_id is null) as canonical_customer_id_nulls
    from {{ ref('stg_online_retail_ii') }}
)
select
    rs.*,
    cs.*,
    sf.is_approved_snapshot
from raw_stats rs
cross join canonical_stats cs
cross join snapshot_flag sf
where rs.raw_invoice_nulls <> 0
   or rs.raw_stock_code_nulls <> 0
   or rs.raw_quantity_nulls <> 0
   or rs.raw_invoice_date_nulls <> 0
   or rs.raw_price_nulls <> 0
   or rs.raw_country_nulls <> 0
   or rs.raw_blank_strings <> 0
   or cs.canonical_req_nulls <> 0
   or (
       sf.is_approved_snapshot
       and (
           rs.raw_customer_id_nulls <> 243007
           or rs.raw_description_nulls <> 4382
           or cs.canonical_customer_id_nulls <> 235151
           or cs.canonical_description_nulls <> 4275
       )
   )

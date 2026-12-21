-- Group 6 Date and Identifier Format Invariants (independent of baseline model)
-- Verifies raw date completeness, invoice/customer format invariants, exclusion of
-- UNKNOWN/UNRESOLVED StockCodes from VALID_SALE, and approved snapshot expectations.

with snapshot_flag as (
    select exists (
        select 1
        from {{ source('ops_metadata', 'ingestion_batches') }}
        where source_sha256 = 'bcbe73b35f5b7babf197fb0cb983a11f5d9ff929078d4aa53d171b1f2df2e980'
    ) as is_approved_snapshot
),
raw_checks as (
    select
        count(*) filter (where invoice_date is null) as raw_null_dates,
        count(*) filter (where customer_id is not null and customer_id ~ '^[0-9]{5}$') as raw_valid_5digit_cust,
        count(*) filter (where customer_id is not null and not (customer_id ~ '^[0-9]{5}$')) as raw_invalid_cust
    from {{ source('raw_online_retail_ii', 'online_retail_ii') }}
),
stockcode_collisions as (
    select count(*) filter (where cnt > 1) as collision_count
    from (
        select nullif(upper(btrim(stock_code)), '') as norm_sc, count(distinct stock_code) as cnt
        from {{ source('raw_online_retail_ii', 'online_retail_ii') }}
        where stock_code is not null
        group by 1
    ) t
),
canonical_checks as (
    select
        count(*) filter (where not (invoice_normalized ~ '^[CA]?[0-9]{6}$')) as invalid_invoice_fmt,
        count(*) filter (where stockcode_status in ('UNKNOWN', 'UNRESOLVED') and record_class = 'VALID_SALE') as leaked_unknown_unresolved,
        count(distinct stock_code_normalized) filter (where stockcode_status = 'UNKNOWN') as unknown_distinct,
        count(*) filter (where stockcode_status = 'UNKNOWN' and stock_code_normalized in ('C3', 'GIFT')) as expected_unknown_rows,
        count(distinct stock_code_normalized) filter (where stockcode_status = 'UNRESOLVED') as unresolved_distinct,
        count(*) filter (where stockcode_status = 'UNRESOLVED') as unresolved_rows
    from {{ ref('stg_online_retail_ii') }}
)
select rc.*, sc.collision_count, cc.*
from raw_checks rc
cross join stockcode_collisions sc
cross join canonical_checks cc
cross join snapshot_flag sf
where rc.raw_null_dates <> 0
   or rc.raw_invalid_cust <> 0
   or cc.invalid_invoice_fmt <> 0
   or cc.leaked_unknown_unresolved <> 0
   or (
       sf.is_approved_snapshot
       and (
           sc.collision_count <> 174
           or rc.raw_valid_5digit_cust <> 824364
           or cc.unknown_distinct <> 2
           or cc.expected_unknown_rows <> 2
           or cc.unresolved_distinct <> 36
           or cc.unresolved_rows <> 179
       )
   )

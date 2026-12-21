-- Test 7: The 7 top-level classes are mutually exclusive (1 row per raw_record_id) and exhaustive.
with dup_or_invalid as (
    select 'invalid_or_null_class' as failure_type, raw_record_id as ref_id
    from {{ ref('stg_online_retail_ii') }}
    where record_class is null
       or record_class not in (
           'VALID_SALE',
           'CANCELLATION_RETURN',
           'NON_MERCHANDISE_FEE',
           'ACCOUNTING_ADJUSTMENT',
           'INVENTORY_ADJUSTMENT',
           'ZERO_PRICE_LINE',
           'ANOMALOUS_RECORD'
       )
),
multi_row as (
    select 'duplicate_raw_record_id_in_staging' as failure_type, raw_record_id as ref_id
    from {{ ref('stg_online_retail_ii') }}
    group by raw_record_id
    having count(*) > 1
),
class_sum_check as (
    select
        'class_sum_mismatch' as failure_type,
        (select count(*) from {{ ref('stg_online_retail_ii') }}) as ref_id
    where (
        select count(*)
        from {{ ref('stg_online_retail_ii') }}
        where record_class in (
            'VALID_SALE',
            'CANCELLATION_RETURN',
            'NON_MERCHANDISE_FEE',
            'ACCOUNTING_ADJUSTMENT',
            'INVENTORY_ADJUSTMENT',
            'ZERO_PRICE_LINE',
            'ANOMALOUS_RECORD'
        )
    ) <> (
        select count(*)
        from {{ ref('stg_online_retail_ii__source_audit') }}
        where source_authority_status = 'AUTHORITATIVE'
          and exact_duplicate_rank = 1
    )
)
select * from dup_or_invalid
union all
select * from multi_row
union all
select * from class_sum_check

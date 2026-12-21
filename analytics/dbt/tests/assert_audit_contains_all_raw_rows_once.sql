-- Test 1: Every raw source row appears in stg_online_retail_ii__source_audit exactly once.
with raw_cnt as (
    select count(*) as cnt from {{ source('raw_online_retail_ii', 'online_retail_ii') }}
),
audit_cnt as (
    select
        count(*) as cnt,
        count(distinct raw_record_id) as distinct_ids
    from {{ ref('stg_online_retail_ii__source_audit') }}
),
missing_in_audit as (
    select r.raw_record_id
    from {{ source('raw_online_retail_ii', 'online_retail_ii') }} r
    left join {{ ref('stg_online_retail_ii__source_audit') }} a
        on a.raw_record_id = r.raw_record_id
    where a.raw_record_id is null
)
select 'count_mismatch' as failure_reason, raw_cnt.cnt as raw_rows, audit_cnt.cnt as audit_rows
from raw_cnt, audit_cnt
where raw_cnt.cnt <> audit_cnt.cnt
   or audit_cnt.cnt <> audit_cnt.distinct_ids
union all
select 'missing_raw_record_id' as failure_reason, raw_record_id as raw_rows, 0 as audit_rows
from missing_in_audit

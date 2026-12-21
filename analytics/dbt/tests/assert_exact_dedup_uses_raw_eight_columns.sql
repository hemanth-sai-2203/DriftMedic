-- Test 4: Exact duplicate detection uses ALL 8 original raw columns (NULL-equal semantics).
-- Fails if (a) any duplicate raw 8-column group survives into stg_online_retail_ii, or
-- (b) any flagged duplicate in source_audit lacks an exact 8-raw-column match in stg_online_retail_ii.
with remaining_dups as (
    select
        'duplicate_raw_tuple_in_staging' as failure_type,
        count(*) as dup_count
    from {{ ref('stg_online_retail_ii') }}
    group by
        invoice,
        stock_code,
        description,
        quantity,
        invoice_date,
        price,
        customer_id,
        country
    having count(*) > 1
),
orphan_flagged_dups as (
    select
        'flagged_dup_without_raw_survivor' as failure_type,
        a.raw_record_id as dup_count
    from {{ ref('stg_online_retail_ii__source_audit') }} a
    left join {{ ref('stg_online_retail_ii') }} s
        on a.invoice is not distinct from s.invoice
       and a.stock_code is not distinct from s.stock_code
       and a.description is not distinct from s.description
       and a.quantity is not distinct from s.quantity
       and a.invoice_date is not distinct from s.invoice_date
       and a.price is not distinct from s.price
       and a.customer_id is not distinct from s.customer_id
       and a.country is not distinct from s.country
    where a.source_authority_status = 'AUTHORITATIVE'
      and a.is_exact_duplicate = true
      and s.raw_record_id is null
)
select * from remaining_dups
union all
select * from orphan_flagged_dups

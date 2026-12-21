-- Test 6: Repeated (invoice, stock_code) pairs with differing raw 8-column values are all preserved.
with auth_distinct_rows as (
    select distinct
        invoice,
        stock_code,
        description,
        quantity,
        invoice_date,
        price,
        customer_id,
        country
    from {{ ref('stg_online_retail_ii__source_audit') }}
    where source_authority_status = 'AUTHORITATIVE'
),
auth_pair_cardinality as (
    select invoice, stock_code, count(*) as distinct_tuple_cnt
    from auth_distinct_rows
    group by invoice, stock_code
    having count(*) > 1
),
staged_pair_cardinality as (
    select invoice, stock_code, count(*) as staged_row_cnt
    from {{ ref('stg_online_retail_ii') }}
    group by invoice, stock_code
)
select
    a.invoice,
    a.stock_code,
    a.distinct_tuple_cnt,
    coalesce(s.staged_row_cnt, 0) as staged_row_cnt
from auth_pair_cardinality a
left join staged_pair_cardinality s
    on a.invoice is not distinct from s.invoice
   and a.stock_code is not distinct from s.stock_code
where coalesce(s.staged_row_cnt, 0) <> a.distinct_tuple_cnt

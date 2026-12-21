-- Test 9: Non-C negative-quantity zero-price write-offs (3,393 in snapshot) must be
-- classified as INVENTORY_ADJUSTMENT and never swallowed by ZERO_PRICE_LINE.
with misclassified as (
    select
        'misclassified_writeoff' as failure_type,
        raw_record_id as ref_val
    from {{ ref('stg_online_retail_ii') }}
    where invoice_normalized is not null
      and left(invoice_normalized, 1) <> 'C'
      and quantity < 0
      and price = 0
      and record_class = 'ZERO_PRICE_LINE'
),
snapshot_count_check as (
    select
        'snapshot_writeoff_count_mismatch' as failure_type,
        count(*) as ref_val
    from {{ ref('stg_online_retail_ii') }}
    where batch_id = '{{ var("approved_source_batch_id") }}'
      and invoice_normalized is not null
      and left(invoice_normalized, 1) <> 'C'
      and quantity < 0
      and price = 0
      and record_class = 'INVENTORY_ADJUSTMENT'
    having (select count(*) from {{ ref('stg_online_retail_ii') }} where batch_id = '{{ var("approved_source_batch_id") }}') > 0
       and count(*) <> {{ var("expected_non_c_neg_qty_zero_price_rows") }}
)
select * from misclassified
union all
select * from snapshot_count_check

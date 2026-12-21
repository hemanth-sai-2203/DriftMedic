-- Group 4 Quantity Invariants (independent of baseline model)
-- Ensures zero-quantity/non-integral quantities are 0, non-C negative-quantity zero-price
-- write-offs remain INVENTORY_ADJUSTMENT (never ZERO_PRICE_LINE), and fixed-snapshot
-- negative quantity counts match approved expectations.

with snapshot_flag as (
    select exists (
        select 1
        from {{ source('ops_metadata', 'ingestion_batches') }}
        where source_sha256 = 'bcbe73b35f5b7babf197fb0cb983a11f5d9ff929078d4aa53d171b1f2df2e980'
    ) as is_approved_snapshot
),
raw_qty as (
    select
        count(*) filter (where quantity = 0) as raw_zero_qty,
        count(*) filter (where quantity is not null and quantity::numeric <> trunc(quantity::numeric)) as raw_non_int_qty,
        count(*) filter (where quantity < 0) as raw_neg_qty
    from {{ source('raw_online_retail_ii', 'online_retail_ii') }}
),
canonical_qty as (
    select
        count(*) filter (where quantity = 0) as canonical_zero_qty,
        count(*) filter (where quantity < 0 and record_class = 'CANCELLATION_RETURN') as cancel_return_neg_qty,
        count(*) filter (where quantity < 0 and record_class = 'INVENTORY_ADJUSTMENT') as inv_adj_neg_qty,
        count(*) filter (where left(invoice_normalized, 1) <> 'C' and quantity < 0 and price = 0 and record_class = 'ZERO_PRICE_LINE') as misclassified_writeoffs
    from {{ ref('stg_online_retail_ii') }}
)
select rq.*, cq.*
from raw_qty rq
cross join canonical_qty cq
cross join snapshot_flag sf
where rq.raw_zero_qty <> 0
   or rq.raw_non_int_qty <> 0
   or cq.canonical_zero_qty <> 0
   or cq.misclassified_writeoffs <> 0
   or (
       sf.is_approved_snapshot
       and (
           rq.raw_neg_qty <> 22950
           or cq.cancel_return_neg_qty <> 17913
           or cq.inv_adj_neg_qty <> 3393
       )
   )

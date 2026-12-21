-- Group 3 Repeated (Invoice, StockCode) Invariants (independent of baseline model)
-- Primary definition uses original (invoice, stock_code) matching stg_online_retail_ii.is_repeated_invoice_stock;
-- normalized (invoice_normalized, stock_code_normalized) diagnostics are also verified against Phase 2 profiling.

with snapshot_flag as (
    select exists (
        select 1
        from {{ source('ops_metadata', 'ingestion_batches') }}
        where source_sha256 = 'bcbe73b35f5b7babf197fb0cb983a11f5d9ff929078d4aa53d171b1f2df2e980'
    ) as is_approved_snapshot
),
orig_pairs as (
    select
        count(*) filter (where cnt > 1) as orig_repeated_pairs,
        sum(cnt - 1) filter (where cnt > 1) as orig_extra_lines,
        sum(cnt) filter (where cnt > 1) as orig_total_lines,
        count(*) filter (where cnt > 1 and dq > 1) as orig_diff_qty_pairs,
        count(*) filter (where cnt > 1 and dp > 1) as orig_diff_price_pairs
    from (
        select invoice, stock_code, count(*) as cnt,
               count(distinct quantity) as dq, count(distinct price) as dp
        from {{ ref('stg_online_retail_ii') }}
        group by invoice, stock_code
    ) t
),
norm_pairs as (
    select
        count(*) filter (where cnt > 1) as norm_repeated_pairs,
        sum(cnt - 1) filter (where cnt > 1) as norm_extra_lines,
        count(*) filter (where cnt > 1 and dq > 1) as norm_diff_qty_pairs,
        count(*) filter (where cnt > 1 and dp > 1) as norm_diff_price_pairs
    from (
        select invoice_normalized, stock_code_normalized, count(*) as cnt,
               count(distinct quantity) as dq, count(distinct price) as dp
        from {{ ref('stg_online_retail_ii') }}
        group by invoice_normalized, stock_code_normalized
    ) t
),
staging_flag as (
    select count(*) filter (where is_repeated_invoice_stock = true) as flagged_rows
    from {{ ref('stg_online_retail_ii') }}
)
select op.*, np.*, sf_flag.flagged_rows
from orig_pairs op
cross join norm_pairs np
cross join staging_flag sf_flag
cross join snapshot_flag sf
where op.orig_total_lines <> sf_flag.flagged_rows
   or (
       sf.is_approved_snapshot
       and (
           op.orig_repeated_pairs <> 11162
           or op.orig_extra_lines <> 11612
           or op.orig_total_lines <> 22774
           or op.orig_diff_qty_pairs <> 10967
           or op.orig_diff_price_pairs <> 929
           or np.norm_repeated_pairs <> 11165
           or np.norm_extra_lines <> 11615
           or np.norm_diff_qty_pairs <> 10970
           or np.norm_diff_price_pairs <> 932
       )
   )

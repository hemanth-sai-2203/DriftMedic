-- Group 2 Duplicate & Overlap Invariants (independent of baseline model)
-- Verifies exact reconciliation 1,067,371 = 22,523 + 11,812 + 1,033,036 and
-- ensures the 321 shared Dec 1-9 duplicates are never double-counted.

with snapshot_flag as (
    select exists (
        select 1
        from {{ source('ops_metadata', 'ingestion_batches') }}
        where source_sha256 = 'bcbe73b35f5b7babf197fb0cb983a11f5d9ff929078d4aa53d171b1f2df2e980'
    ) as is_approved_snapshot
),
audit_counts as (
    select
        count(*) as raw_total,
        count(*) filter (where source_authority_status = 'SUPERSEDED_BY_SHEET_AUTHORITY') as superseded_overlap,
        count(*) filter (
            where source_sheet = 'Year 2010-2011'
              and invoice_date >= timestamp '2010-12-01 00:00:00'
              and invoice_date < timestamp '2010-12-10 00:00:00'
        ) as sheet2_overlap,
        count(*) filter (where source_authority_status = 'AUTHORITATIVE' and is_exact_duplicate = true) as dups_removed
    from {{ ref('stg_online_retail_ii__source_audit') }}
),
within_sheet_dups as (
    select
        sum(case when source_sheet = 'Year 2009-2010' then cnt - 1 else 0 end) as sheet1_within_dups,
        sum(case when source_sheet = 'Year 2010-2011' then cnt - 1 else 0 end) as sheet2_within_dups
    from (
        select source_sheet, count(*) as cnt
        from {{ source('raw_online_retail_ii', 'online_retail_ii') }}
        group by source_sheet, invoice, stock_code, description, quantity, invoice_date, price, customer_id, country
        having count(*) > 1
    ) d
),
canonical_dups as (
    select
        (select count(*) from {{ ref('stg_online_retail_ii') }}) as canonical_total,
        coalesce((
            select sum(cnt - 1)
            from (
                select count(*) as cnt
                from {{ ref('stg_online_retail_ii') }}
                group by invoice, stock_code, description, quantity, invoice_date, price, customer_id, country
                having count(*) > 1
            ) cd
        ), 0) as canonical_exact_dups
)
select
    ac.*,
    wd.sheet1_within_dups,
    wd.sheet2_within_dups,
    cd.*
from audit_counts ac
cross join within_sheet_dups wd
cross join canonical_dups cd
cross join snapshot_flag sf
where cd.canonical_exact_dups <> 0
   or ac.raw_total <> (ac.superseded_overlap + ac.dups_removed + cd.canonical_total)
   or (
       sf.is_approved_snapshot
       and (
           ac.raw_total <> 1067371
           or ac.superseded_overlap <> 22523
           or ac.sheet2_overlap <> 22523
           or wd.sheet1_within_dups <> 6865
           or wd.sheet2_within_dups <> 5268
           or ac.dups_removed <> 11812
           or cd.canonical_total <> 1033036
       )
   )

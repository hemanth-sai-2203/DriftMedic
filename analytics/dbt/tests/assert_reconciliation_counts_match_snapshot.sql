-- Test 5: Snapshot reconciliation counts match the approved Phase 2/3 contract (via dbt vars).
-- Guarded by approved_source_batch_id so future distinct source versions are not falsely broken.
with audit_stats as (
    select
        count(*) as raw_rows,
        count(*) filter (where source_authority_status = 'SUPERSEDED_BY_SHEET_AUTHORITY') as superseded_rows,
        count(*) filter (where source_authority_status = 'AUTHORITATIVE') as authoritative_rows,
        count(*) filter (where source_authority_status = 'AUTHORITATIVE' and is_exact_duplicate = true) as exact_dups_removed,
        count(*) filter (where source_authority_status = 'UNRESOLVED_SOURCE_AUTHORITY') as unresolved_authority_rows
    from {{ ref('stg_online_retail_ii__source_audit') }}
    where batch_id = '{{ var("approved_source_batch_id") }}'
),
staged_stats as (
    select count(*) as canonical_rows
    from {{ ref('stg_online_retail_ii') }}
    where batch_id = '{{ var("approved_source_batch_id") }}'
),
batch_present as (
    select count(*) as present from audit_stats where raw_rows > 0
)
select
    a.raw_rows,
    a.superseded_rows,
    a.authoritative_rows,
    a.exact_dups_removed,
    a.unresolved_authority_rows,
    s.canonical_rows
from audit_stats a
cross join staged_stats s
cross join batch_present b
where b.present > 0
  and (
      a.raw_rows <> {{ var("expected_raw_rows") }}
      or a.superseded_rows <> {{ var("expected_superseded_overlap_rows") }}
      or a.authoritative_rows <> {{ var("expected_authoritative_rows") }}
      or a.exact_dups_removed <> {{ var("expected_exact_duplicates_removed") }}
      or a.unresolved_authority_rows <> 0
      or s.canonical_rows <> {{ var("expected_canonical_staged_rows") }}
      or (a.raw_rows <> a.superseded_rows + a.exact_dups_removed + s.canonical_rows)
  )

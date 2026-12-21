-- Group 8 Volume, Provenance & Batch Invariants (independent of baseline model)
-- Verifies ops batch/file metadata, zero duplicate source-position keys,
-- raw-to-audit-to-canonical reconciliation, and expected trading-day coverage.

with snapshot_flag as (
    select exists (
        select 1
        from {{ source('ops_metadata', 'ingestion_batches') }}
        where source_sha256 = 'bcbe73b35f5b7babf197fb0cb983a11f5d9ff929078d4aa53d171b1f2df2e980'
    ) as is_approved_snapshot
),
batch_stats as (
    select
        count(*) filter (where extraction_status = 'SUCCEEDED' and load_status = 'LOADED' and overall_reconciliation_passed = true) as ok_batches
    from {{ source('ops_metadata', 'ingestion_batches') }}
),
file_stats as (
    select
        count(*) filter (where header_validation_passed = true and reconciliation_passed = true) as ok_files
    from {{ source('ops_metadata', 'ingestion_batch_files') }}
),
raw_stats as (
    select
        count(*) as raw_rows,
        count(distinct (batch_id, source_sheet, source_row_number)) as distinct_source_keys,
        count(*) filter (where raw_record_id is null or batch_id is null or source_sheet is null or source_row_number is null or loaded_at_utc is null) as missing_provenance
    from {{ source('raw_online_retail_ii', 'online_retail_ii') }}
),
audit_stats as (
    select
        count(*) as audit_rows,
        count(*) filter (where source_authority_status = 'AUTHORITATIVE') as auth_rows,
        count(*) filter (where source_authority_status = 'SUPERSEDED_BY_SHEET_AUTHORITY') as superseded_rows,
        count(*) filter (where source_authority_status = 'AUTHORITATIVE' and is_exact_duplicate = true) as dup_removed_rows
    from {{ ref('stg_online_retail_ii__source_audit') }}
),
canonical_stats as (
    select count(*) as canonical_rows
    from {{ ref('stg_online_retail_ii') }}
),
calendar_stats as (
    select count(*) as missing_trading_days
    from {{ ref('dim_trading_calendar') }} cal
    left join (select distinct event_date from {{ ref('stg_online_retail_ii') }}) act
        on act.event_date = cal.date_day
    where cal.is_expected_trading_day = true
      and act.event_date is null
)
select bs.*, fs.*, rs.*, aus.*, cs.*, cls.*
from batch_stats bs
cross join file_stats fs
cross join raw_stats rs
cross join audit_stats aus
cross join canonical_stats cs
cross join calendar_stats cls
cross join snapshot_flag sf
where bs.ok_batches <> 1
   or fs.ok_files <> 2
   or rs.raw_rows <> rs.distinct_source_keys
   or rs.missing_provenance <> 0
   or rs.raw_rows <> aus.audit_rows
   or (rs.raw_rows - (aus.superseded_rows + aus.dup_removed_rows + cs.canonical_rows)) <> 0
   or cls.missing_trading_days <> 0
   or (
       sf.is_approved_snapshot
       and (
           rs.raw_rows <> 1067371
           or aus.audit_rows <> 1067371
           or aus.auth_rows <> 1044848
           or cs.canonical_rows <> 1033036
       )
   )

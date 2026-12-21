-- Test 2: No row matching authoritative Phase 2 sheet/date rules is superseded or unresolved (and vice versa).
select
    raw_record_id,
    source_sheet,
    invoice_date,
    source_authority_status
from {{ ref('stg_online_retail_ii__source_audit') }}
where (
    source_sheet = 'Year 2009-2010'
    and invoice_date < timestamp '{{ var("sheet_authority_cutoff") }}'
    and source_authority_status <> 'AUTHORITATIVE'
)
or (
    source_sheet = 'Year 2010-2011'
    and invoice_date >= timestamp '{{ var("sheet_authority_cutoff") }}'
    and source_authority_status <> 'AUTHORITATIVE'
)
or (
    source_sheet = 'Year 2009-2010'
    and invoice_date >= timestamp '{{ var("sheet_authority_cutoff") }}'
    and source_authority_status <> 'SUPERSEDED_BY_SHEET_AUTHORITY'
)
or (
    (invoice_date is null or source_sheet not in ('Year 2009-2010', 'Year 2010-2011')
     or (source_sheet = 'Year 2010-2011' and invoice_date < timestamp '{{ var("sheet_authority_cutoff") }}'))
    and source_authority_status <> 'UNRESOLVED_SOURCE_AUTHORITY'
)

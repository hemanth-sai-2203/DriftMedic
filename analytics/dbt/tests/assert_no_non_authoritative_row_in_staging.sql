-- Test 3: No non-authoritative overlap row or exact duplicate enters canonical stg_online_retail_ii.
select
    raw_record_id,
    source_sheet,
    invoice_date,
    source_authority_status,
    exact_duplicate_rank,
    is_exact_duplicate
from {{ ref('stg_online_retail_ii') }}
where source_authority_status <> 'AUTHORITATIVE'
   or exact_duplicate_rank <> 1
   or is_exact_duplicate is distinct from false
   or (source_sheet = 'Year 2009-2010' and invoice_date >= timestamp '{{ var("sheet_authority_cutoff") }}')

{{
    config(
        materialized='view'
    )
}}

/*
  Model A: stg_online_retail_ii__source_audit
  -------------------------------------------
  Retains 100% of raw.online_retail_ii rows with zero deletions while exposing:
    1. Separate normalized columns alongside untouched raw columns.
    2. Deterministic source-sheet authority status (Phase 2 contract cutoff: 2010-12-01).
    3. Exact 8-column raw-value duplicate ranking strictly across AUTHORITATIVE rows.

  Notes:
    - Exact duplicate detection intentionally uses the ORIGINAL eight raw columns
      (invoice, stock_code, description, quantity, invoice_date, price, customer_id, country),
      never normalized columns.
    - PostgreSQL PARTITION BY treats NULL values as equal, matching Phase 2's exact-duplicate
      semantics verbatim.
    - Repeated (invoice, stock_code) pairs with differing raw fields are NOT deduplicated.
*/

with source_rows as (

    select
        raw_record_id,
        batch_id,
        source_sheet,
        source_row_number,
        -- Eight original raw source columns (verbatim, unmodified)
        invoice,
        stock_code,
        description,
        quantity,
        invoice_date,
        price,
        customer_id,
        country,
        loaded_at_utc,

        -- Separate normalized representations (raw columns remain intact)
        nullif(upper(btrim(invoice)), '') as invoice_normalized,
        nullif(upper(btrim(stock_code)), '') as stock_code_normalized,
        nullif(upper(btrim(regexp_replace(description, '\s+', ' ', 'g'))), '') as description_normalized,
        invoice_date::date as event_date,

        -- Deterministic source-sheet authority (preserves unexpected sheets/dates for audit)
        case
            when invoice_date is null then 'UNRESOLVED_SOURCE_AUTHORITY'
            when source_sheet = 'Year 2009-2010'
                 and invoice_date < timestamp '{{ var("sheet_authority_cutoff") }}'
                then 'AUTHORITATIVE'
            when source_sheet = 'Year 2009-2010'
                 and invoice_date >= timestamp '{{ var("sheet_authority_cutoff") }}'
                then 'SUPERSEDED_BY_SHEET_AUTHORITY'
            when source_sheet = 'Year 2010-2011'
                 and invoice_date >= timestamp '{{ var("sheet_authority_cutoff") }}'
                then 'AUTHORITATIVE'
            when source_sheet = 'Year 2010-2011'
                 and invoice_date < timestamp '{{ var("sheet_authority_cutoff") }}'
                then 'UNRESOLVED_SOURCE_AUTHORITY'
            else 'UNRESOLVED_SOURCE_AUTHORITY'
        end as source_authority_status

    from {{ source('raw_online_retail_ii', 'online_retail_ii') }}

),

ranked as (

    select
        source_rows.*,
        case
            when source_authority_status = 'AUTHORITATIVE' then
                row_number() over (
                    partition by
                        source_authority_status,
                        invoice,
                        stock_code,
                        description,
                        quantity,
                        invoice_date,
                        price,
                        customer_id,
                        country
                    order by
                        batch_id asc,
                        source_sheet asc,
                        source_row_number asc,
                        raw_record_id asc
                )
            else null
        end as exact_duplicate_rank

    from source_rows

),

final as (

    select
        raw_record_id,
        batch_id,
        source_sheet,
        source_row_number,
        loaded_at_utc,

        invoice,
        stock_code,
        description,
        quantity,
        invoice_date,
        price,
        customer_id,
        country,

        invoice_normalized,
        stock_code_normalized,
        description_normalized,
        event_date,

        source_authority_status,
        exact_duplicate_rank,
        case
            when source_authority_status = 'AUTHORITATIVE' and exact_duplicate_rank > 1 then true
            when source_authority_status = 'AUTHORITATIVE' and exact_duplicate_rank = 1 then false
            else null
        end as is_exact_duplicate

    from ranked

)

select * from final

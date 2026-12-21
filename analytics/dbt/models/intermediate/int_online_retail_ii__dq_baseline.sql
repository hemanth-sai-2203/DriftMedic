{{
    config(
        materialized='table'
    )
}}

/*
  Intermediate Model: int_online_retail_ii__dq_baseline
  -----------------------------------------------------
  Reproducible SQL-based data-quality baseline measurement model covering Groups 1-8
  of the approved DriftMedic DQ metric catalogue (docs/dataset_contract.md Section 10),
  with Group 9 (Simulated Event/Ingestion Freshness) explicitly marked DEFERRED.

  Design principles:
    - Single-pass CTE aggregations per warehouse relation to avoid repeated full-table scans
      across ~1.07M raw rows and ~1.03M canonical staging rows.
    - Keeps RAW, SOURCE_AUDIT, CANONICAL_STAGING, OPS_METADATA, and CALENDAR_SPINE scopes
      strictly separated with explicit denominators.
    - Uses exact PostgreSQL NUMERIC arithmetic (never FLOAT/DOUBLE PRECISION) and NULL-safe
      division via NULLIF(denominator, 0).
    - Distinguishes HARD_INVARIANT, APPROVED_EXPECTATION, EMPIRICAL_CHARACTERISTIC, and
      DEFERRED_CAPABILITY.
    - Never hardcodes observed database results; expected_baseline_value is populated only
      for approved fixed-snapshot contract expectations or hard invariants.
*/

with batch_context as (

    select
        max(batch_id) as source_batch_id,
        count(*) filter (
            where batch_id = 'online_retail_ii_raw_bcbe73b35f5b'
              and extraction_status = 'SUCCEEDED'
              and load_status = 'LOADED'
              and overall_reconciliation_passed = true
        )::numeric(18, 3) as expected_batch_present_count,
        count(*)::numeric(18, 0) as total_batch_rows
    from {{ source('ops_metadata', 'ingestion_batches') }}

),

batch_file_context as (

    select
        count(*) filter (
            where batch_id = 'online_retail_ii_raw_bcbe73b35f5b'
              and header_validation_passed = true
              and reconciliation_passed = true
        )::numeric(18, 3) as valid_batch_file_count,
        count(*)::numeric(18, 0) as total_batch_file_rows
    from {{ source('ops_metadata', 'ingestion_batch_files') }}

),

raw_metrics as (

    select
        count(*)::numeric(18, 0) as raw_row_count,
        count(*) filter (where source_sheet = 'Year 2009-2010')::numeric(18, 0) as sheet1_row_count,
        count(*) filter (where source_sheet = 'Year 2010-2011')::numeric(18, 0) as sheet2_row_count,

        -- Group 1: Raw NULL counts & blank-string check (never double-counts NULL)
        count(*) filter (where invoice is null)::numeric(18, 3) as raw_invoice_null_count,
        count(*) filter (where stock_code is null)::numeric(18, 3) as raw_stock_code_null_count,
        count(*) filter (where description is null)::numeric(18, 3) as raw_description_null_count,
        count(*) filter (where quantity is null)::numeric(18, 3) as raw_quantity_null_count,
        count(*) filter (where invoice_date is null)::numeric(18, 3) as raw_invoice_date_null_count,
        count(*) filter (where price is null)::numeric(18, 3) as raw_price_null_count,
        count(*) filter (where customer_id is null)::numeric(18, 3) as raw_customer_id_null_count,
        count(*) filter (where country is null)::numeric(18, 3) as raw_country_null_count,
        count(*) filter (
            where (invoice is not null and btrim(invoice) = '')
               or (stock_code is not null and btrim(stock_code) = '')
               or (description is not null and btrim(description) = '')
               or (customer_id is not null and btrim(customer_id) = '')
               or (country is not null and btrim(country) = '')
        )::numeric(18, 3) as raw_text_blank_or_whitespace_count,

        -- Group 4: Raw quantity checks
        count(*) filter (where quantity = 0)::numeric(18, 3) as raw_quantity_zero_count,
        count(*) filter (where quantity < 0)::numeric(18, 3) as raw_quantity_negative_count,
        -- quantity is INTEGER in raw.online_retail_ii; non-integral count is structurally 0
        count(*) filter (where quantity is not null and quantity::numeric <> trunc(quantity::numeric))::numeric(18, 3) as raw_quantity_non_integral_count,

        -- Group 5: Raw price checks
        count(*) filter (where price = 0)::numeric(18, 3) as raw_price_zero_count,
        count(*) filter (where price < 0)::numeric(18, 3) as raw_price_negative_count,
        count(*) filter (where price is not null and (price * 100) <> trunc(price * 100))::numeric(18, 3) as raw_price_three_decimals_count,

        -- Group 6: Raw date & customer ID format checks
        count(*) filter (where customer_id is not null)::numeric(18, 0) as raw_customer_id_non_null_count,
        count(*) filter (where customer_id is not null and customer_id ~ '^[0-9]{5}$')::numeric(18, 3) as raw_customer_id_valid_5_digit_count,
        count(*) filter (where customer_id is not null and not (customer_id ~ '^[0-9]{5}$'))::numeric(18, 3) as raw_customer_id_non_5_digit_count
    from {{ source('raw_online_retail_ii', 'online_retail_ii') }}

),

raw_stockcode_collisions as (

    select
        count(*)::numeric(18, 0) as raw_distinct_normalized_stockcode_count,
        count(*) filter (where raw_variant_count > 1)::numeric(18, 3) as raw_stockcode_normalization_collision_count
    from (
        select
            nullif(upper(btrim(stock_code)), '') as stock_code_normalized,
            count(distinct stock_code) as raw_variant_count
        from {{ source('raw_online_retail_ii', 'online_retail_ii') }}
        where stock_code is not null
        group by nullif(upper(btrim(stock_code)), '')
    ) sc

),

within_sheet_duplicates as (

    select
        sum(case when source_sheet = 'Year 2009-2010' then greatest(row_mult - 1, 0) else 0 end)::numeric(18, 3) as sheet1_within_dup_count,
        sum(case when source_sheet = 'Year 2010-2011' then greatest(row_mult - 1, 0) else 0 end)::numeric(18, 3) as sheet2_within_dup_count
    from (
        select
            source_sheet,
            count(*) as row_mult
        from {{ source('raw_online_retail_ii', 'online_retail_ii') }}
        group by
            source_sheet,
            invoice,
            stock_code,
            description,
            quantity,
            invoice_date,
            price,
            customer_id,
            country
        having count(*) > 1
    ) d

),

source_audit_metrics as (

    select
        count(*)::numeric(18, 3) as source_audit_row_count,
        count(*) filter (where source_authority_status = 'SUPERSEDED_BY_SHEET_AUTHORITY')::numeric(18, 3) as superseded_overlap_row_count,
        count(*) filter (
            where source_sheet = 'Year 2010-2011'
              and invoice_date >= timestamp '2010-12-01 00:00:00'
              and invoice_date < timestamp '2010-12-10 00:00:00'
        )::numeric(18, 3) as sheet2_dec_overlap_row_count,
        count(*) filter (where source_authority_status = 'AUTHORITATIVE')::numeric(18, 3) as authoritative_pre_dedup_row_count,
        count(*) filter (where source_authority_status = 'AUTHORITATIVE' and is_exact_duplicate = true)::numeric(18, 3) as exact_duplicates_removed_count
    from {{ ref('stg_online_retail_ii__source_audit') }}

),

canonical_row_metrics as (

    select
        count(*)::numeric(18, 0) as canonical_row_count,

        -- Group 1: Canonical NULL counts
        count(*) filter (where description is null)::numeric(18, 3) as canonical_description_null_count,
        count(*) filter (where customer_id is null)::numeric(18, 3) as canonical_customer_id_null_count,
        count(*) filter (where invoice is null or stock_code is null or quantity is null or invoice_date is null or price is null or country is null)::numeric(18, 3) as canonical_required_field_null_count,

        -- Group 3: Repeated (Invoice, StockCode) line total
        count(*) filter (where is_repeated_invoice_stock = true)::numeric(18, 3) as repeated_invoice_stock_lines_total_count,

        -- Group 4: Canonical quantity checks
        count(*) filter (where quantity = 0)::numeric(18, 3) as canonical_quantity_zero_count,
        count(*) filter (where quantity < 0)::numeric(18, 3) as canonical_quantity_negative_total_count,
        count(*) filter (where quantity < 0 and record_class = 'CANCELLATION_RETURN')::numeric(18, 3) as canonical_neg_qty_cancellation_return_count,
        count(*) filter (where quantity < 0 and record_class = 'INVENTORY_ADJUSTMENT')::numeric(18, 3) as canonical_neg_qty_inventory_adjustment_count,
        count(*) filter (where is_unexpected_non_c_neg_qty_priced = true)::numeric(18, 3) as canonical_neg_qty_non_c_priced_count,

        -- Group 5: Canonical price checks
        count(*) filter (where price = 0)::numeric(18, 3) as canonical_price_zero_count,
        count(*) filter (where price < 0)::numeric(18, 3) as canonical_price_negative_count,
        count(*) filter (where price < 0 and left(invoice_normalized, 1) <> 'A')::numeric(18, 3) as canonical_price_negative_non_a_count,
        count(*) filter (where (price * 100) <> trunc(price * 100))::numeric(18, 3) as canonical_price_three_decimals_count,
        count(*) filter (where record_class = 'VALID_SALE' and price = 0)::numeric(18, 3) as canonical_price_zero_valid_sale_count,

        -- Group 6: Canonical identifier & StockCode status checks
        count(*) filter (where not (invoice_normalized ~ '^[CA]?[0-9]{6}$'))::numeric(18, 3) as canonical_invalid_invoice_format_count,
        count(*) filter (where stockcode_status = 'UNKNOWN')::numeric(18, 3) as canonical_unknown_stockcode_row_count,
        count(*) filter (where stockcode_status = 'UNRESOLVED')::numeric(18, 3) as canonical_unresolved_stockcode_row_count,
        count(distinct stock_code_normalized) filter (where stockcode_status = 'UNKNOWN')::numeric(18, 3) as canonical_unknown_stockcode_distinct_count,
        count(distinct stock_code_normalized) filter (where stockcode_status = 'UNRESOLVED')::numeric(18, 3) as canonical_unresolved_stockcode_distinct_count,
        count(distinct stock_code_normalized) filter (where matched_rule_group <> 'CONFIRMED_MERCHANDISE_PATTERN')::numeric(18, 3) as canonical_non_merch_pattern_distinct_count,
        count(distinct stock_code_normalized)::numeric(18, 0) as canonical_distinct_stockcode_count
    from {{ ref('stg_online_retail_ii') }}

),

canonical_exact_duplicates_check as (

    select
        coalesce(sum(row_mult - 1), 0)::numeric(18, 3) as canonical_exact_duplicates_remaining_count
    from (
        select
            count(*) as row_mult
        from {{ ref('stg_online_retail_ii') }}
        group by
            invoice,
            stock_code,
            description,
            quantity,
            invoice_date,
            price,
            customer_id,
            country
        having count(*) > 1
    ) cd

),

repeated_pair_raw_metrics as (

    select
        count(*)::numeric(18, 0) as distinct_invoice_stock_pair_count,
        count(*) filter (where pair_line_count > 1)::numeric(18, 3) as repeated_pair_count,
        coalesce(sum(case when pair_line_count > 1 then pair_line_count - 1 else 0 end), 0)::numeric(18, 3) as repeated_pair_extra_lines_count,
        count(*) filter (where pair_line_count > 1 and distinct_qty_count > 1)::numeric(18, 3) as repeated_pair_differing_qty_count,
        count(*) filter (where pair_line_count > 1 and distinct_price_count > 1)::numeric(18, 3) as repeated_pair_differing_price_count
    from (
        select
            invoice,
            stock_code,
            count(*) as pair_line_count,
            count(distinct quantity) as distinct_qty_count,
            count(distinct price) as distinct_price_count
        from {{ ref('stg_online_retail_ii') }}
        group by invoice, stock_code
    ) p

),

repeated_pair_norm_metrics as (

    select
        count(*)::numeric(18, 0) as distinct_norm_pair_count,
        count(*) filter (where pair_line_count > 1)::numeric(18, 3) as norm_repeated_pair_count,
        coalesce(sum(case when pair_line_count > 1 then pair_line_count - 1 else 0 end), 0)::numeric(18, 3) as norm_repeated_pair_extra_lines_count
    from (
        select
            invoice_normalized,
            stock_code_normalized,
            count(*) as pair_line_count
        from {{ ref('stg_online_retail_ii') }}
        group by invoice_normalized, stock_code_normalized
    ) pn

),

invoice_consistency_metrics as (

    select
        count(*)::numeric(18, 0) as distinct_invoice_count,
        count(*) filter (where distinct_country_count > 1)::numeric(18, 3) as multi_country_invoice_count,
        count(*) filter (where distinct_customer_count > 1)::numeric(18, 3) as multi_customer_invoice_count,
        count(*) filter (where null_cust_rows > 0 and non_null_cust_rows > 0)::numeric(18, 3) as mixed_null_customer_invoice_count,
        count(*) filter (where distinct_event_date_count > 1)::numeric(18, 3) as multi_date_invoice_count,
        count(*) filter (where pos_qty_rows > 0 and neg_qty_rows > 0)::numeric(18, 3) as mixed_sign_invoice_count
    from (
        select
            invoice_normalized,
            count(distinct country) as distinct_country_count,
            count(distinct customer_id) as distinct_customer_count,
            count(*) filter (where customer_id is null) as null_cust_rows,
            count(*) filter (where customer_id is not null) as non_null_cust_rows,
            count(distinct event_date) as distinct_event_date_count,
            count(*) filter (where quantity > 0) as pos_qty_rows,
            count(*) filter (where quantity < 0) as neg_qty_rows
        from {{ ref('stg_online_retail_ii') }}
        group by invoice_normalized
    ) inv

),

customer_country_metrics as (

    select
        count(*)::numeric(18, 0) as distinct_customer_count,
        count(*) filter (where distinct_country_count > 1)::numeric(18, 3) as multi_country_customer_count
    from (
        select
            customer_id,
            count(distinct country) as distinct_country_count
        from {{ ref('stg_online_retail_ii') }}
        where customer_id is not null
        group by customer_id
    ) cust

),

raw_schema_check as (

    select
        count(*) filter (
            where (column_name = 'raw_record_id' and data_type = 'bigint' and is_nullable = 'NO' and is_identity = 'YES' and identity_generation = 'ALWAYS')
               or (column_name = 'batch_id' and data_type = 'text' and is_nullable = 'NO')
               or (column_name = 'source_sheet' and data_type = 'text' and is_nullable = 'NO')
               or (column_name = 'source_row_number' and data_type = 'integer' and is_nullable = 'NO')
               or (column_name = 'invoice' and data_type = 'text' and is_nullable = 'YES')
               or (column_name = 'stock_code' and data_type = 'text' and is_nullable = 'YES')
               or (column_name = 'description' and data_type = 'text' and is_nullable = 'YES')
               or (column_name = 'quantity' and data_type = 'integer' and is_nullable = 'YES')
               or (column_name = 'invoice_date' and data_type = 'timestamp without time zone' and is_nullable = 'YES')
               or (column_name = 'price' and data_type = 'numeric' and numeric_precision = 14 and numeric_scale = 3 and is_nullable = 'YES')
               or (column_name = 'customer_id' and data_type = 'text' and is_nullable = 'YES')
               or (column_name = 'country' and data_type = 'text' and is_nullable = 'YES')
               or (column_name = 'loaded_at_utc' and data_type = 'timestamp with time zone' and is_nullable = 'NO')
        )::numeric(18, 3) as valid_raw_schema_column_count,
        count(*)::numeric(18, 0) as actual_raw_schema_column_count
    from information_schema.columns
    where table_schema = 'raw'
      and table_name = 'online_retail_ii'

),

calendar_coverage_check as (

    select
        count(*) filter (where cal.is_expected_trading_day = true)::numeric(18, 0) as expected_trading_days_count,
        count(*) filter (where cal.is_expected_trading_day = true and act.event_date is null)::numeric(18, 3) as missing_expected_trading_days_count
    from {{ ref('dim_trading_calendar') }} cal
    left join (
        select distinct event_date
        from {{ ref('stg_online_retail_ii') }}
    ) act
        on act.event_date = cal.date_day

),

raw_measurements as (

    -- =========================================================================
    -- GROUP 1: Column NULL rates
    -- =========================================================================
    select
        1 as metric_group_number,
        'GROUP_1_COLUMN_NULL_RATES' as metric_group,
        'raw_invoice_null_count' as metric_name,
        'RAW' as measurement_scope,
        rm.raw_invoice_null_count as observed_value,
        rm.raw_row_count as denominator,
        0::numeric(18, 3) as expected_baseline_value,
        'HARD_INVARIANT' as baseline_category,
        'MEASURED' as measurement_status,
        'Count of NULL Invoice values in raw.online_retail_ii' as metric_description
    from raw_metrics rm

    union all
    select 1, 'GROUP_1_COLUMN_NULL_RATES', 'raw_stock_code_null_count', 'RAW',
        rm.raw_stock_code_null_count, rm.raw_row_count, 0::numeric(18, 3), 'HARD_INVARIANT', 'MEASURED',
        'Count of NULL StockCode values in raw.online_retail_ii'
    from raw_metrics rm

    union all
    select 1, 'GROUP_1_COLUMN_NULL_RATES', 'raw_description_null_count', 'RAW',
        rm.raw_description_null_count, rm.raw_row_count, 4382::numeric(18, 3), 'APPROVED_EXPECTATION', 'MEASURED',
        'Count of NULL Description values in raw.online_retail_ii'
    from raw_metrics rm

    union all
    select 1, 'GROUP_1_COLUMN_NULL_RATES', 'raw_quantity_null_count', 'RAW',
        rm.raw_quantity_null_count, rm.raw_row_count, 0::numeric(18, 3), 'HARD_INVARIANT', 'MEASURED',
        'Count of NULL Quantity values in raw.online_retail_ii'
    from raw_metrics rm

    union all
    select 1, 'GROUP_1_COLUMN_NULL_RATES', 'raw_invoice_date_null_count', 'RAW',
        rm.raw_invoice_date_null_count, rm.raw_row_count, 0::numeric(18, 3), 'HARD_INVARIANT', 'MEASURED',
        'Count of NULL InvoiceDate values in raw.online_retail_ii'
    from raw_metrics rm

    union all
    select 1, 'GROUP_1_COLUMN_NULL_RATES', 'raw_price_null_count', 'RAW',
        rm.raw_price_null_count, rm.raw_row_count, 0::numeric(18, 3), 'HARD_INVARIANT', 'MEASURED',
        'Count of NULL Price values in raw.online_retail_ii'
    from raw_metrics rm

    union all
    select 1, 'GROUP_1_COLUMN_NULL_RATES', 'raw_customer_id_null_count', 'RAW',
        rm.raw_customer_id_null_count, rm.raw_row_count, 243007::numeric(18, 3), 'APPROVED_EXPECTATION', 'MEASURED',
        'Count of NULL Customer ID values in raw.online_retail_ii'
    from raw_metrics rm

    union all
    select 1, 'GROUP_1_COLUMN_NULL_RATES', 'raw_country_null_count', 'RAW',
        rm.raw_country_null_count, rm.raw_row_count, 0::numeric(18, 3), 'HARD_INVARIANT', 'MEASURED',
        'Count of NULL Country values in raw.online_retail_ii'
    from raw_metrics rm

    union all
    select 1, 'GROUP_1_COLUMN_NULL_RATES', 'raw_text_blank_or_whitespace_count', 'RAW',
        rm.raw_text_blank_or_whitespace_count, rm.raw_row_count, 0::numeric(18, 3), 'HARD_INVARIANT', 'MEASURED',
        'Count of non-NULL raw text rows containing empty or whitespace-only strings (never double-counts NULL)'
    from raw_metrics rm

    union all
    select 1, 'GROUP_1_COLUMN_NULL_RATES', 'canonical_description_null_count', 'CANONICAL_STAGING',
        cm.canonical_description_null_count, cm.canonical_row_count, 4275::numeric(18, 3), 'APPROVED_EXPECTATION', 'MEASURED',
        'Count of NULL Description values in canonical staging.stg_online_retail_ii'
    from canonical_row_metrics cm

    union all
    select 1, 'GROUP_1_COLUMN_NULL_RATES', 'canonical_customer_id_null_count', 'CANONICAL_STAGING',
        cm.canonical_customer_id_null_count, cm.canonical_row_count, 235151::numeric(18, 3), 'APPROVED_EXPECTATION', 'MEASURED',
        'Count of NULL Customer ID values in canonical staging.stg_online_retail_ii'
    from canonical_row_metrics cm

    union all
    select 1, 'GROUP_1_COLUMN_NULL_RATES', 'canonical_required_field_null_count', 'CANONICAL_STAGING',
        cm.canonical_required_field_null_count, cm.canonical_row_count, 0::numeric(18, 3), 'HARD_INVARIANT', 'MEASURED',
        'Count of canonical rows with NULL in any non-nullable-contract field (invoice, stock_code, quantity, invoice_date, price, country)'
    from canonical_row_metrics cm

    -- =========================================================================
    -- GROUP 2: Exact and overlap duplicate rate
    -- =========================================================================
    union all
    select 2, 'GROUP_2_EXACT_AND_OVERLAP_DUPLICATES', 'cross_sheet_dec_2010_overlap_sheet1_superseded_count', 'SOURCE_AUDIT',
        sam.superseded_overlap_row_count, rm.raw_row_count, 22523::numeric(18, 3), 'APPROVED_EXPECTATION', 'MEASURED',
        'Sheet 1 (Year 2009-2010) Dec 1-9 2010 overlap rows superseded by sheet authority'
    from source_audit_metrics sam cross join raw_metrics rm

    union all
    select 2, 'GROUP_2_EXACT_AND_OVERLAP_DUPLICATES', 'cross_sheet_dec_2010_overlap_sheet2_retained_count', 'SOURCE_AUDIT',
        sam.sheet2_dec_overlap_row_count, rm.raw_row_count, 22523::numeric(18, 3), 'APPROVED_EXPECTATION', 'MEASURED',
        'Sheet 2 (Year 2010-2011) Dec 1-9 2010 overlap rows retained as authoritative'
    from source_audit_metrics sam cross join raw_metrics rm

    union all
    select 2, 'GROUP_2_EXACT_AND_OVERLAP_DUPLICATES', 'within_sheet_exact_duplicates_sheet1_count', 'RAW',
        wsd.sheet1_within_dup_count, rm.sheet1_row_count, 6865::numeric(18, 3), 'APPROVED_EXPECTATION', 'MEASURED',
        'Within-sheet exact 8-column duplicates inside Year 2009-2010 (includes 321 Dec 1-9 overlap duplicates)'
    from within_sheet_duplicates wsd cross join raw_metrics rm

    union all
    select 2, 'GROUP_2_EXACT_AND_OVERLAP_DUPLICATES', 'within_sheet_exact_duplicates_sheet2_count', 'RAW',
        wsd.sheet2_within_dup_count, rm.sheet2_row_count, 5268::numeric(18, 3), 'APPROVED_EXPECTATION', 'MEASURED',
        'Within-sheet exact 8-column duplicates inside Year 2010-2011 (includes 321 Dec 1-9 overlap duplicates)'
    from within_sheet_duplicates wsd cross join raw_metrics rm

    union all
    select 2, 'GROUP_2_EXACT_AND_OVERLAP_DUPLICATES', 'exact_duplicates_removed_after_authority_count', 'SOURCE_AUDIT',
        sam.exact_duplicates_removed_count, rm.raw_row_count, 11812::numeric(18, 3), 'APPROVED_EXPECTATION', 'MEASURED',
        'Exact 8-column duplicates removed across authoritative rows without double-counting the 321 shared overlap duplicates'
    from source_audit_metrics sam cross join raw_metrics rm

    union all
    select 2, 'GROUP_2_EXACT_AND_OVERLAP_DUPLICATES', 'canonical_exact_duplicates_remaining_count', 'CANONICAL_STAGING',
        ced.canonical_exact_duplicates_remaining_count, cm.canonical_row_count, 0::numeric(18, 3), 'HARD_INVARIANT', 'MEASURED',
        'Excess exact 8-column duplicates remaining in canonical staging.stg_online_retail_ii (must be 0)'
    from canonical_exact_duplicates_check ced cross join canonical_row_metrics cm

    -- =========================================================================
    -- GROUP 3: Repeated (Invoice, StockCode) rate (never auto-deleted)
    -- =========================================================================
    union all
    select 3, 'GROUP_3_REPEATED_INVOICE_STOCKCODE', 'repeated_invoice_stock_pair_count', 'CANONICAL_STAGING',
        rpm.repeated_pair_count, rpm.distinct_invoice_stock_pair_count, 11162::numeric(18, 3), 'APPROVED_EXPECTATION', 'MEASURED',
        'Primary Group 3: Distinct original (invoice, stock_code) pairs appearing >1 time in canonical staging'
    from repeated_pair_raw_metrics rpm

    union all
    select 3, 'GROUP_3_REPEATED_INVOICE_STOCKCODE', 'repeated_invoice_stock_extra_lines_count', 'CANONICAL_STAGING',
        rpm.repeated_pair_extra_lines_count, cm.canonical_row_count, 11612::numeric(18, 3), 'APPROVED_EXPECTATION', 'MEASURED',
        'Primary Group 3: Additional transaction lines beyond the first occurrence per original (invoice, stock_code) pair'
    from repeated_pair_raw_metrics rpm cross join canonical_row_metrics cm

    union all
    select 3, 'GROUP_3_REPEATED_INVOICE_STOCKCODE', 'repeated_invoice_stock_lines_total_count', 'CANONICAL_STAGING',
        cm.repeated_invoice_stock_lines_total_count, cm.canonical_row_count, 22774::numeric(18, 3), 'APPROVED_EXPECTATION', 'MEASURED',
        'Total canonical rows flagged with is_repeated_invoice_stock = true (original (invoice, stock_code) key)'
    from canonical_row_metrics cm

    union all
    select 3, 'GROUP_3_REPEATED_INVOICE_STOCKCODE', 'repeated_invoice_stock_differing_qty_pairs_count', 'CANONICAL_STAGING',
        rpm.repeated_pair_differing_qty_count, rpm.repeated_pair_count::numeric(18, 0), null::numeric(18, 3), 'EMPIRICAL_CHARACTERISTIC', 'MEASURED',
        'Repeated original (invoice, stock_code) pairs with differing Quantity values (denominator = repeated pairs)'
    from repeated_pair_raw_metrics rpm

    union all
    select 3, 'GROUP_3_REPEATED_INVOICE_STOCKCODE', 'repeated_invoice_stock_differing_price_pairs_count', 'CANONICAL_STAGING',
        rpm.repeated_pair_differing_price_count, rpm.repeated_pair_count::numeric(18, 0), null::numeric(18, 3), 'EMPIRICAL_CHARACTERISTIC', 'MEASURED',
        'Repeated original (invoice, stock_code) pairs with differing Price values (denominator = repeated pairs)'
    from repeated_pair_raw_metrics rpm

    union all
    select 3, 'GROUP_3_REPEATED_INVOICE_STOCKCODE', 'repeated_invoice_stock_normalized_pair_count', 'CANONICAL_STAGING',
        rpnm.norm_repeated_pair_count, rpnm.distinct_norm_pair_count, 11165::numeric(18, 3), 'EMPIRICAL_CHARACTERISTIC', 'MEASURED',
        'Diagnostic: Distinct normalized (invoice_normalized, stock_code_normalized) repeated pairs (matches Phase 2 profiling)'
    from repeated_pair_norm_metrics rpnm

    union all
    select 3, 'GROUP_3_REPEATED_INVOICE_STOCKCODE', 'repeated_invoice_stock_normalized_extra_lines_count', 'CANONICAL_STAGING',
        rpnm.norm_repeated_pair_extra_lines_count, cm.canonical_row_count, 11615::numeric(18, 3), 'EMPIRICAL_CHARACTERISTIC', 'MEASURED',
        'Diagnostic: Additional lines per normalized (invoice_normalized, stock_code_normalized) repeated pair (matches Phase 2 profiling)'
    from repeated_pair_norm_metrics rpnm cross join canonical_row_metrics cm

    -- =========================================================================
    -- GROUP 4: Invalid quantity rate
    -- =========================================================================
    union all
    select 4, 'GROUP_4_INVALID_QUANTITY', 'raw_quantity_zero_count', 'RAW',
        rm.raw_quantity_zero_count, rm.raw_row_count, 0::numeric(18, 3), 'HARD_INVARIANT', 'MEASURED',
        'Count of Quantity = 0 rows in raw.online_retail_ii'
    from raw_metrics rm

    union all
    select 4, 'GROUP_4_INVALID_QUANTITY', 'raw_quantity_non_integral_count', 'RAW',
        rm.raw_quantity_non_integral_count, rm.raw_row_count, 0::numeric(18, 3), 'HARD_INVARIANT', 'MEASURED',
        'Count of non-integral Quantity values in raw.online_retail_ii'
    from raw_metrics rm

    union all
    select 4, 'GROUP_4_INVALID_QUANTITY', 'raw_quantity_negative_count', 'RAW',
        rm.raw_quantity_negative_count, rm.raw_row_count, 22950::numeric(18, 3), 'APPROVED_EXPECTATION', 'MEASURED',
        'Total negative Quantity rows in raw.online_retail_ii (legitimate returns & inventory adjustments; not auto-invalid)'
    from raw_metrics rm

    union all
    select 4, 'GROUP_4_INVALID_QUANTITY', 'canonical_quantity_zero_count', 'CANONICAL_STAGING',
        cm.canonical_quantity_zero_count, cm.canonical_row_count, 0::numeric(18, 3), 'HARD_INVARIANT', 'MEASURED',
        'Count of Quantity = 0 rows in canonical staging.stg_online_retail_ii'
    from canonical_row_metrics cm

    union all
    select 4, 'GROUP_4_INVALID_QUANTITY', 'canonical_quantity_negative_total_count', 'CANONICAL_STAGING',
        cm.canonical_quantity_negative_total_count, cm.canonical_row_count, null::numeric(18, 3), 'EMPIRICAL_CHARACTERISTIC', 'MEASURED',
        'Total negative Quantity rows in canonical staging across all record classes'
    from canonical_row_metrics cm

    union all
    select 4, 'GROUP_4_INVALID_QUANTITY', 'canonical_neg_qty_cancellation_return_count', 'CANONICAL_STAGING',
        cm.canonical_neg_qty_cancellation_return_count, cm.canonical_row_count, null::numeric(18, 3), 'EMPIRICAL_CHARACTERISTIC', 'MEASURED',
        'Negative Quantity rows classified as CANCELLATION_RETURN in canonical staging'
    from canonical_row_metrics cm

    union all
    select 4, 'GROUP_4_INVALID_QUANTITY', 'canonical_neg_qty_inventory_adjustment_count', 'CANONICAL_STAGING',
        cm.canonical_neg_qty_inventory_adjustment_count, cm.canonical_row_count, 3393::numeric(18, 3), 'APPROVED_EXPECTATION', 'MEASURED',
        'Non-C negative Quantity rows classified as INVENTORY_ADJUSTMENT in canonical staging'
    from canonical_row_metrics cm

    union all
    select 4, 'GROUP_4_INVALID_QUANTITY', 'canonical_neg_qty_non_c_priced_count', 'CANONICAL_STAGING',
        cm.canonical_neg_qty_non_c_priced_count, cm.canonical_row_count, 0::numeric(18, 3), 'HARD_INVARIANT', 'MEASURED',
        'Non-C negative Quantity rows with Price > 0 (unexpected missing C-prefix)'
    from canonical_row_metrics cm

    -- =========================================================================
    -- GROUP 5: Invalid price rate
    -- =========================================================================
    union all
    select 5, 'GROUP_5_INVALID_PRICE', 'raw_price_zero_count', 'RAW',
        rm.raw_price_zero_count, rm.raw_row_count, 6202::numeric(18, 3), 'APPROVED_EXPECTATION', 'MEASURED',
        'Count of Price = 0 rows in raw.online_retail_ii'
    from raw_metrics rm

    union all
    select 5, 'GROUP_5_INVALID_PRICE', 'raw_price_negative_count', 'RAW',
        rm.raw_price_negative_count, rm.raw_row_count, 5::numeric(18, 3), 'APPROVED_EXPECTATION', 'MEASURED',
        'Count of Price < 0 rows in raw.online_retail_ii (all A-prefix bad debt)'
    from raw_metrics rm

    union all
    select 5, 'GROUP_5_INVALID_PRICE', 'raw_price_three_decimals_count', 'RAW',
        rm.raw_price_three_decimals_count, rm.raw_row_count, 18::numeric(18, 3), 'APPROVED_EXPECTATION', 'MEASURED',
        'Count of raw Price values requiring 3 decimal places (NUMERIC(14,3))'
    from raw_metrics rm

    union all
    select 5, 'GROUP_5_INVALID_PRICE', 'canonical_price_zero_count', 'CANONICAL_STAGING',
        cm.canonical_price_zero_count, cm.canonical_row_count, null::numeric(18, 3), 'EMPIRICAL_CHARACTERISTIC', 'MEASURED',
        'Count of Price = 0 rows in canonical staging.stg_online_retail_ii'
    from canonical_row_metrics cm

    union all
    select 5, 'GROUP_5_INVALID_PRICE', 'canonical_price_negative_count', 'CANONICAL_STAGING',
        cm.canonical_price_negative_count, cm.canonical_row_count, 5::numeric(18, 3), 'APPROVED_EXPECTATION', 'MEASURED',
        'Count of Price < 0 rows in canonical staging.stg_online_retail_ii'
    from canonical_row_metrics cm

    union all
    select 5, 'GROUP_5_INVALID_PRICE', 'canonical_price_negative_non_a_prefix_count', 'CANONICAL_STAGING',
        cm.canonical_price_negative_non_a_count, cm.canonical_row_count, 0::numeric(18, 3), 'HARD_INVARIANT', 'MEASURED',
        'Count of Price < 0 rows outside A-prefix bad-debt invoices (must be 0)'
    from canonical_row_metrics cm

    union all
    select 5, 'GROUP_5_INVALID_PRICE', 'canonical_price_three_decimals_count', 'CANONICAL_STAGING',
        cm.canonical_price_three_decimals_count, cm.canonical_row_count, null::numeric(18, 3), 'EMPIRICAL_CHARACTERISTIC', 'MEASURED',
        'Count of canonical staging Price values requiring 3 decimal places'
    from canonical_row_metrics cm

    union all
    select 5, 'GROUP_5_INVALID_PRICE', 'canonical_price_zero_valid_sale_count', 'CANONICAL_STAGING',
        cm.canonical_price_zero_valid_sale_count, cm.canonical_row_count, 0::numeric(18, 3), 'HARD_INVARIANT', 'MEASURED',
        'Count of VALID_SALE rows with Price = 0 (must be 0)'
    from canonical_row_metrics cm

    -- =========================================================================
    -- GROUP 6: Invalid date and identifier formats
    -- =========================================================================
    union all
    select 6, 'GROUP_6_INVALID_DATE_AND_ID_FORMATS', 'raw_stockcode_normalization_collision_count', 'RAW',
        rsc.raw_stockcode_normalization_collision_count, rsc.raw_distinct_normalized_stockcode_count, 174::numeric(18, 3), 'APPROVED_EXPECTATION', 'MEASURED',
        'Distinct normalized StockCodes with >1 raw case/whitespace variant in raw.online_retail_ii'
    from raw_stockcode_collisions rsc

    union all
    select 6, 'GROUP_6_INVALID_DATE_AND_ID_FORMATS', 'raw_customer_id_valid_5_digit_count', 'RAW',
        rm.raw_customer_id_valid_5_digit_count, rm.raw_row_count, 824364::numeric(18, 3), 'APPROVED_EXPECTATION', 'MEASURED',
        'Count of non-NULL raw Customer ID values matching strict 5-digit identifier format'
    from raw_metrics rm

    union all
    select 6, 'GROUP_6_INVALID_DATE_AND_ID_FORMATS', 'raw_customer_id_non_5_digit_count', 'RAW',
        rm.raw_customer_id_non_5_digit_count, rm.raw_customer_id_non_null_count, 0::numeric(18, 3), 'HARD_INVARIANT', 'MEASURED',
        'Count of non-NULL raw Customer ID values failing strict ^[0-9]{5}$ format check'
    from raw_metrics rm

    union all
    select 6, 'GROUP_6_INVALID_DATE_AND_ID_FORMATS', 'canonical_invalid_invoice_format_count', 'CANONICAL_STAGING',
        cm.canonical_invalid_invoice_format_count, cm.canonical_row_count, 0::numeric(18, 3), 'HARD_INVARIANT', 'MEASURED',
        'Count of canonical rows failing ^[CA]?[0-9]{6}$ invoice identifier format'
    from canonical_row_metrics cm

    union all
    select 6, 'GROUP_6_INVALID_DATE_AND_ID_FORMATS', 'canonical_unknown_stockcode_distinct_count', 'CANONICAL_STAGING',
        cm.canonical_unknown_stockcode_distinct_count, cm.canonical_distinct_stockcode_count, 2::numeric(18, 3), 'APPROVED_EXPECTATION', 'MEASURED',
        'Distinct UNKNOWN StockCodes in canonical staging (expected C3 and GIFT)'
    from canonical_row_metrics cm

    union all
    select 6, 'GROUP_6_INVALID_DATE_AND_ID_FORMATS', 'canonical_unknown_stockcode_row_count', 'CANONICAL_STAGING',
        cm.canonical_unknown_stockcode_row_count, cm.canonical_row_count, null::numeric(18, 3), 'EMPIRICAL_CHARACTERISTIC', 'MEASURED',
        'Row count of UNKNOWN StockCodes in canonical staging (excluded from sales KPIs)'
    from canonical_row_metrics cm

    union all
    select 6, 'GROUP_6_INVALID_DATE_AND_ID_FORMATS', 'canonical_unresolved_stockcode_distinct_count', 'CANONICAL_STAGING',
        cm.canonical_unresolved_stockcode_distinct_count, cm.canonical_distinct_stockcode_count, null::numeric(18, 3), 'EMPIRICAL_CHARACTERISTIC', 'MEASURED',
        'Distinct UNRESOLVED StockCodes in canonical staging (DCGS*, PADS, SP1002)'
    from canonical_row_metrics cm

    union all
    select 6, 'GROUP_6_INVALID_DATE_AND_ID_FORMATS', 'canonical_unresolved_stockcode_row_count', 'CANONICAL_STAGING',
        cm.canonical_unresolved_stockcode_row_count, cm.canonical_row_count, null::numeric(18, 3), 'EMPIRICAL_CHARACTERISTIC', 'MEASURED',
        'Row count of UNRESOLVED StockCodes in canonical staging (excluded from sales KPIs)'
    from canonical_row_metrics cm

    union all
    select 6, 'GROUP_6_INVALID_DATE_AND_ID_FORMATS', 'canonical_non_merch_pattern_distinct_count', 'CANONICAL_STAGING',
        cm.canonical_non_merch_pattern_distinct_count, cm.canonical_distinct_stockcode_count, null::numeric(18, 3), 'EMPIRICAL_CHARACTERISTIC', 'MEASURED',
        'Distinct normalized StockCodes outside CONFIRMED_MERCHANDISE_PATTERN in canonical staging'
    from canonical_row_metrics cm

    -- =========================================================================
    -- GROUP 7: Schema and invoice consistency
    -- =========================================================================
    union all
    select 7, 'GROUP_7_SCHEMA_AND_INVOICE_CONSISTENCY', 'raw_schema_valid_column_count', 'RAW_SCHEMA',
        rsc.valid_raw_schema_column_count, rsc.actual_raw_schema_column_count, 13::numeric(18, 3), 'HARD_INVARIANT', 'MEASURED',
        'Columns in raw.online_retail_ii matching Phase 4 DDL exact names and PostgreSQL data types'
    from raw_schema_check rsc

    union all
    select 7, 'GROUP_7_SCHEMA_AND_INVOICE_CONSISTENCY', 'multi_country_invoice_count', 'CANONICAL_STAGING',
        icm.multi_country_invoice_count, icm.distinct_invoice_count, 0::numeric(18, 3), 'HARD_INVARIANT', 'MEASURED',
        'Distinct invoices spanning >1 Country in canonical staging (must be 0)'
    from invoice_consistency_metrics icm

    union all
    select 7, 'GROUP_7_SCHEMA_AND_INVOICE_CONSISTENCY', 'multi_customer_invoice_count', 'CANONICAL_STAGING',
        icm.multi_customer_invoice_count, icm.distinct_invoice_count, 0::numeric(18, 3), 'HARD_INVARIANT', 'MEASURED',
        'Distinct invoices spanning >1 non-NULL Customer ID in canonical staging (must be 0)'
    from invoice_consistency_metrics icm

    union all
    select 7, 'GROUP_7_SCHEMA_AND_INVOICE_CONSISTENCY', 'mixed_null_customer_invoice_count', 'CANONICAL_STAGING',
        icm.mixed_null_customer_invoice_count, icm.distinct_invoice_count, 0::numeric(18, 3), 'HARD_INVARIANT', 'MEASURED',
        'Distinct invoices mixing NULL and non-NULL Customer IDs in canonical staging (must be 0)'
    from invoice_consistency_metrics icm

    union all
    select 7, 'GROUP_7_SCHEMA_AND_INVOICE_CONSISTENCY', 'multi_date_invoice_count', 'CANONICAL_STAGING',
        icm.multi_date_invoice_count, icm.distinct_invoice_count, 0::numeric(18, 3), 'HARD_INVARIANT', 'MEASURED',
        'Distinct invoices spanning >1 event_date in canonical staging (must be 0)'
    from invoice_consistency_metrics icm

    union all
    select 7, 'GROUP_7_SCHEMA_AND_INVOICE_CONSISTENCY', 'mixed_sign_invoice_count', 'CANONICAL_STAGING',
        icm.mixed_sign_invoice_count, icm.distinct_invoice_count, 0::numeric(18, 3), 'HARD_INVARIANT', 'MEASURED',
        'Distinct invoices mixing positive and negative Quantities in canonical staging (must be 0)'
    from invoice_consistency_metrics icm

    union all
    select 7, 'GROUP_7_SCHEMA_AND_INVOICE_CONSISTENCY', 'multi_country_customer_count', 'CANONICAL_STAGING',
        ccm.multi_country_customer_count, ccm.distinct_customer_count, 13::numeric(18, 3), 'EMPIRICAL_CHARACTERISTIC', 'MEASURED',
        'Distinct non-NULL customers associated with >1 Country (informational only; not an invariant violation)'
    from customer_country_metrics ccm

    -- =========================================================================
    -- GROUP 8: Raw and deduplicated volume plus missing batch
    -- =========================================================================
    union all
    select 8, 'GROUP_8_VOLUME_AND_MISSING_BATCH', 'ops_expected_batch_present_count', 'OPS_METADATA',
        bc.expected_batch_present_count, bc.total_batch_rows, 1::numeric(18, 3), 'HARD_INVARIANT', 'MEASURED',
        'Count of succeeded/loaded online_retail_ii_raw_bcbe73b35f5b batch records in ops.ingestion_batches'
    from batch_context bc

    union all
    select 8, 'GROUP_8_VOLUME_AND_MISSING_BATCH', 'ops_valid_batch_file_count', 'OPS_METADATA',
        bfc.valid_batch_file_count, bfc.total_batch_file_rows, 2::numeric(18, 3), 'HARD_INVARIANT', 'MEASURED',
        'Count of header-validated, reconciled worksheet files in ops.ingestion_batch_files'
    from batch_file_context bfc

    union all
    select 8, 'GROUP_8_VOLUME_AND_MISSING_BATCH', 'raw_total_row_count', 'RAW',
        rm.raw_row_count::numeric(18, 3), rm.raw_row_count, 1067371::numeric(18, 3), 'APPROVED_EXPECTATION', 'MEASURED',
        'Total raw source rows loaded into raw.online_retail_ii'
    from raw_metrics rm

    union all
    select 8, 'GROUP_8_VOLUME_AND_MISSING_BATCH', 'source_audit_total_row_count', 'SOURCE_AUDIT',
        sam.source_audit_row_count, rm.raw_row_count, 1067371::numeric(18, 3), 'HARD_INVARIANT', 'MEASURED',
        'Total rows exposed by staging.stg_online_retail_ii__source_audit (must equal raw)'
    from source_audit_metrics sam cross join raw_metrics rm

    union all
    select 8, 'GROUP_8_VOLUME_AND_MISSING_BATCH', 'authoritative_pre_dedup_row_count', 'SOURCE_AUDIT',
        sam.authoritative_pre_dedup_row_count, rm.raw_row_count, 1044848::numeric(18, 3), 'APPROVED_EXPECTATION', 'MEASURED',
        'Authoritative rows remaining after superseding Sheet 1 Dec 1-9 overlap'
    from source_audit_metrics sam cross join raw_metrics rm

    union all
    select 8, 'GROUP_8_VOLUME_AND_MISSING_BATCH', 'canonical_staging_row_count', 'CANONICAL_STAGING',
        cm.canonical_row_count::numeric(18, 3), rm.raw_row_count, 1033036::numeric(18, 3), 'APPROVED_EXPECTATION', 'MEASURED',
        'Canonical deduplicated rows in staging.stg_online_retail_ii'
    from canonical_row_metrics cm cross join raw_metrics rm

    union all
    select 8, 'GROUP_8_VOLUME_AND_MISSING_BATCH', 'raw_to_canonical_reconciliation_diff', 'SOURCE_AUDIT',
        (rm.raw_row_count - (sam.superseded_overlap_row_count + sam.exact_duplicates_removed_count + cm.canonical_row_count))::numeric(18, 3),
        rm.raw_row_count, 0::numeric(18, 3), 'HARD_INVARIANT', 'MEASURED',
        'Reconciliation residual: raw - (superseded_overlap + exact_duplicates_removed + canonical_staging)'
    from raw_metrics rm
    cross join source_audit_metrics sam
    cross join canonical_row_metrics cm

    union all
    select 8, 'GROUP_8_VOLUME_AND_MISSING_BATCH', 'missing_expected_trading_days_count', 'CALENDAR_SPINE',
        ccc.missing_expected_trading_days_count, ccc.expected_trading_days_count, 0::numeric(18, 3), 'HARD_INVARIANT', 'MEASURED',
        'Expected trading days in marts.dim_trading_calendar with zero canonical staging rows'
    from calendar_coverage_check ccc

    -- =========================================================================
    -- GROUP 9: Simulated event/ingestion freshness (Explicitly Deferred)
    -- =========================================================================
    union all
    select
        9 as metric_group_number,
        'GROUP_9_SIMULATED_FRESHNESS' as metric_group,
        'simulated_event_to_ingestion_lag_hours' as metric_name,
        'DEFERRED' as measurement_scope,
        null::numeric(18, 3) as observed_value,
        null::numeric(18, 0) as denominator,
        null::numeric(18, 3) as expected_baseline_value,
        'DEFERRED_CAPABILITY' as baseline_category,
        'DEFERRED' as measurement_status,
        'Explicitly deferred: static UCI Online Retail II archive lacks ingestion-time metadata; freshness must not be derived from InvoiceDate or loaded_at_utc and awaits batch-replay simulation.' as metric_description

)

select
    rm.metric_group_number,
    rm.metric_group,
    rm.metric_name,
    rm.measurement_scope,
    rm.observed_value,
    rm.denominator,
    case
        when rm.observed_value is null or rm.denominator is null or rm.denominator = 0 then null::numeric(18, 8)
        else round(rm.observed_value / rm.denominator, 8)::numeric(18, 8)
    end as observed_rate,
    rm.expected_baseline_value,
    case
        when rm.measurement_status = 'DEFERRED' then 'DEFERRED'
        when rm.baseline_category = 'EMPIRICAL_CHARACTERISTIC' and rm.expected_baseline_value is null then 'INFORMATIONAL'
        when rm.baseline_category = 'EMPIRICAL_CHARACTERISTIC' and rm.observed_value = rm.expected_baseline_value then 'INFORMATIONAL'
        when rm.expected_baseline_value is null then 'NOT_APPLICABLE'
        when rm.observed_value = rm.expected_baseline_value then 'BASELINE_MATCH'
        else 'BASELINE_DEVIATION'
    end as comparison_status,
    rm.baseline_category,
    rm.measurement_status,
    bc.source_batch_id,
    (current_timestamp at time zone 'UTC')::timestamp as measurement_timestamp_utc,
    rm.metric_description
from raw_measurements rm
cross join batch_context bc
order by
    rm.metric_group_number,
    rm.measurement_scope,
    rm.metric_name

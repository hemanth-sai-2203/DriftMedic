{{
    config(
        materialized='table'
    )
}}

/*
  Model B: stg_online_retail_ii
  -----------------------------
  Canonical, deduplicated, deterministically classified staging table for Online Retail II.

  - Retains strictly AUTHORITATIVE rows with exact_duplicate_rank = 1 from
    stg_online_retail_ii__source_audit.
  - Preserves raw_record_id and full source provenance alongside raw and normalized fields.
  - Drives classification directly from generated seeds sourced from
    analytics/config/stockcode_classification.yaml (zero manual duplicate SQL rule lists).
  - Applies the exact 9-step ordered precedence and 7 mutually exclusive top-level classes
    defined in Section 6 of docs/dataset_contract.md.
  - Uses STARTS_WITH() for prefix rules (avoids PostgreSQL LIKE '_' wildcard pitfall on GIFT_0001_).
  - Places Step 4 (non-C quantity < 0 INVENTORY_ADJUSTMENT) explicitly BEFORE Step 6 (ZERO_PRICE_LINE).
  - Never heuristically matches C556445 back to 556444.
*/

with canonical_source as (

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
        is_exact_duplicate
    from {{ ref('stg_online_retail_ii__source_audit') }}
    where source_authority_status = 'AUTHORITATIVE'
      and exact_duplicate_rank = 1

),

with_pair_counts as (

    select
        canonical_source.*,
        count(*) over (partition by invoice, stock_code) as repeated_invoice_stock_count
    from canonical_source

),

policy_meta as (

    select
        max(case when meta_key = 'merchandise_regex' then meta_value end) as merchandise_regex,
        max(case when meta_key = 'unknown_default_class' then meta_value end) as unknown_default_class,
        max(case when meta_key = 'unknown_default_subtype' then meta_value end) as unknown_default_subtype
    from {{ ref('stockcode_classification_meta') }}

),

exact_rules as (

    select
        match_value,
        rule_id,
        rule_group,
        status,
        record_class,
        subtype
    from {{ ref('stockcode_classification_rules') }}
    where match_type = 'EXACT'

),

prefix_rules as (

    select
        match_value,
        rule_id,
        rule_group,
        status,
        record_class,
        subtype
    from {{ ref('stockcode_classification_rules') }}
    where match_type = 'PREFIX'

),

invoice_exceptions as (

    select
        invoice,
        flag_name,
        paired_context_invoice
    from {{ ref('stockcode_invoice_exceptions') }}

),

matched as (

    select
        s.*,
        (s.repeated_invoice_stock_count > 1) as is_repeated_invoice_stock,
        (s.invoice_normalized is not null and left(s.invoice_normalized, 1) = 'C') as is_c_prefix,
        (s.invoice_normalized is not null and left(s.invoice_normalized, 1) = 'A') as is_a_prefix,

        coalesce(er.rule_id, pr.rule_id) as matched_rule_id,
        case
            when er.rule_id is not null then er.rule_group
            when pr.rule_id is not null then pr.rule_group
            when s.stock_code_normalized is not null
                 and s.stock_code_normalized ~ m.merchandise_regex
                then 'CONFIRMED_MERCHANDISE_PATTERN'
            else 'UNKNOWN_FALLBACK'
        end as matched_rule_group,
        case
            when er.rule_id is not null then er.status
            when pr.rule_id is not null then pr.status
            when s.stock_code_normalized is not null
                 and s.stock_code_normalized ~ m.merchandise_regex
                then 'CONFIRMED'
            else 'UNKNOWN'
        end as stockcode_status,
        case
            when er.rule_id is not null then er.record_class
            when pr.rule_id is not null then pr.record_class
            when s.stock_code_normalized is not null
                 and s.stock_code_normalized ~ m.merchandise_regex
                then null
            else m.unknown_default_class
        end as policy_default_class,
        case
            when er.rule_id is not null then er.subtype
            when pr.rule_id is not null then pr.subtype
            when s.stock_code_normalized is not null
                 and s.stock_code_normalized ~ m.merchandise_regex
                then null
            else m.unknown_default_subtype
        end as policy_default_subtype,

        exc.flag_name as exception_flag_name,
        exc.paired_context_invoice

    from with_pair_counts s
    cross join policy_meta m
    left join exact_rules er
        on er.match_value = s.stock_code_normalized
    left join prefix_rules pr
        on s.stock_code_normalized is not null
       and starts_with(s.stock_code_normalized, pr.match_value)
    left join invoice_exceptions exc
        on exc.invoice = s.invoice_normalized

),

classified as (

    select
        matched.*,

        -- Deterministic 9-step precedence -> exactly 7 approved top-level classes
        case
            -- Step 1: Structural / key / zero-quantity validity gate
            when invoice_normalized is null
              or stock_code_normalized is null
              or invoice_date is null
              or quantity is null
              or price is null
              or quantity = 0
              or not (invoice_normalized ~ '^[CA]?[0-9]{6}$')
                then 'ANOMALOUS_RECORD'

            -- Step 2: Accounting invoices, confirmed accounting codes, and negative prices
            when is_a_prefix
              or matched_rule_group = 'CONFIRMED_ACCOUNTING'
              or price < 0
                then 'ACCOUNTING_ADJUSTMENT'

            -- Step 3: Confirmed non-merchandise overrides (includes 23444, 22016, gift_0001_*, S, TEST*)
            when matched_rule_group = 'CONFIRMED_NON_MERCHANDISE'
                then 'NON_MERCHANDISE_FEE'

            -- Step 4: Non-C negative-quantity inventory write-offs (explicitly BEFORE zero-price!)
            when not is_c_prefix and quantity < 0
                then 'INVENTORY_ADJUSTMENT'

            -- Step 5: Remaining unresolved or unknown StockCodes (never enter sales KPIs)
            when stockcode_status in ('UNRESOLVED', 'UNKNOWN')
                then 'ANOMALOUS_RECORD'

            -- Step 6: Zero-price merchandise lines (non-C, quantity > 0)
            when not is_c_prefix and quantity > 0 and price = 0
                then 'ZERO_PRICE_LINE'

            -- Step 7: C-prefix merchandise lines
            when is_c_prefix and quantity < 0 and price > 0
                then 'CANCELLATION_RETURN'
            when is_c_prefix
                then 'ANOMALOUS_RECORD'

            -- Step 8: Standard positive merchandise sales
            when invoice_normalized ~ '^[0-9]{6}$' and quantity > 0 and price > 0
                then 'VALID_SALE'

            -- Step 9: Exhaustive safety fallback
            else 'ANOMALOUS_RECORD'
        end as record_class,

        case
            when invoice_normalized is null
              or stock_code_normalized is null
              or invoice_date is null
              or quantity is null
              or price is null
                then 'STRUCTURAL_INVALID_FIELD'
            when quantity = 0
                then 'ZERO_QUANTITY'
            when not (invoice_normalized ~ '^[CA]?[0-9]{6}$')
                then 'INVALID_INVOICE_FORMAT'

            when is_a_prefix or stock_code_normalized = 'B'
                then 'BAD_DEBT_ADJUSTMENT'
            when stock_code_normalized = 'M' and is_c_prefix and quantity >= 0
                then 'MANUAL_ENTRY_SIGN_ANOMALY'
            when matched_rule_group = 'CONFIRMED_ACCOUNTING'
                then policy_default_subtype
            when price < 0
                then 'UNEXPECTED_NEGATIVE_PRICE'

            when matched_rule_group = 'CONFIRMED_NON_MERCHANDISE'
                then policy_default_subtype

            when not is_c_prefix and quantity < 0 and price > 0
                then 'INVENTORY_ADJ_NONZERO_PRICE_WARNING'
            when not is_c_prefix and quantity < 0 and stockcode_status = 'UNKNOWN'
                then 'INVENTORY_ADJ_UNKNOWN_CODE'
            when not is_c_prefix and quantity < 0 and stockcode_status = 'UNRESOLVED'
                then 'INVENTORY_ADJ_UNRESOLVED_CODE'
            when not is_c_prefix and quantity < 0
                then 'INVENTORY_ADJ_MERCHANDISE'

            when stockcode_status in ('UNRESOLVED', 'UNKNOWN')
                then policy_default_subtype

            when not is_c_prefix and quantity > 0 and price = 0
                then 'ZERO_PRICE_PROMO_OR_CHECK'

            when is_c_prefix and quantity < 0 and price > 0
                then 'MERCHANDISE_CANCELLATION'
            when is_c_prefix
                then 'INVALID_CANCELLATION_SIGN_OR_PRICE'

            when invoice_normalized ~ '^[0-9]{6}$' and quantity > 0 and price > 0
                then 'MERCHANDISE_SALE'

            else 'UNCLASSIFIED_FALLBACK'
        end as record_subtype,

        case
            when invoice_normalized is null
              or stock_code_normalized is null
              or invoice_date is null
              or quantity is null
              or price is null
              or quantity = 0
              or not (invoice_normalized ~ '^[CA]?[0-9]{6}$')
                then 'CONFIRMED'
            when is_a_prefix
              or matched_rule_group = 'CONFIRMED_ACCOUNTING'
              or price < 0
                then 'CONFIRMED'
            when matched_rule_group = 'CONFIRMED_NON_MERCHANDISE'
                then 'CONFIRMED'
            when not is_c_prefix and quantity < 0
                then stockcode_status
            when stockcode_status in ('UNRESOLVED', 'UNKNOWN')
                then stockcode_status
            when not is_c_prefix and quantity > 0 and price = 0
                then 'CONFIRMED'
            when is_c_prefix
                then 'CONFIRMED'
            when invoice_normalized ~ '^[0-9]{6}$' and quantity > 0 and price > 0
                then 'CONFIRMED'
            else 'ANOMALOUS_FALLBACK'
        end as classification_status,

        case
            when invoice_normalized is null or stock_code_normalized is null
              or invoice_date is null or quantity is null or price is null
                then 'Missing required structural field or unparseable value'
            when quantity = 0
                then 'Zero quantity violates sale/return/adjustment semantics'
            when not (invoice_normalized ~ '^[CA]?[0-9]{6}$')
                then 'Invoice identifier fails ^[CA]?[0-9]{6}$ format check'
            when is_a_prefix or stock_code_normalized = 'B'
                then 'A-prefix / StockCode B bad-debt accounting entry (sign-agnostic)'
            when stock_code_normalized = 'M' and is_c_prefix and quantity >= 0
                then 'Manual entry on C-prefix invoice with non-negative quantity (e.g., C496350)'
            when matched_rule_group = 'CONFIRMED_ACCOUNTING' and paired_context_invoice is not null
                then 'Confirmed manual/accounting adjustment (documented clerical reversal context: ' || paired_context_invoice || ')'
            when matched_rule_group = 'CONFIRMED_ACCOUNTING'
                then 'Matched confirmed accounting/adjustment override rule'
            when price < 0
                then 'Unexpected negative price outside accounting codes'
            when matched_rule_group = 'CONFIRMED_NON_MERCHANDISE' and policy_default_subtype = 'DISCOUNT' and quantity < 0
                then 'Confirmed discount (negative reversal)'
            when matched_rule_group = 'CONFIRMED_NON_MERCHANDISE' and policy_default_subtype = 'DISCOUNT' and quantity > 0
                then 'Confirmed discount (positive charge/adjustment)'
            when matched_rule_group = 'CONFIRMED_NON_MERCHANDISE'
                then 'Matched confirmed non-merchandise override rule'
            when not is_c_prefix and quantity < 0 and price > 0
                then 'Non-C negative quantity with positive price (unexpected sign/missing C prefix)'
            when not is_c_prefix and quantity < 0 and stockcode_status = 'UNKNOWN'
                then 'Non-C negative-quantity write-off with unknown StockCode'
            when not is_c_prefix and quantity < 0 and stockcode_status = 'UNRESOLVED'
                then 'Non-C negative-quantity write-off with unresolved StockCode'
            when not is_c_prefix and quantity < 0
                then 'Non-C negative-quantity inventory adjustment (evaluated before zero-price)'
            when stockcode_status = 'UNRESOLVED'
                then 'Unresolved StockCode excluded from merchandise KPIs pending confirmation'
            when stockcode_status = 'UNKNOWN'
                then 'Unseen StockCode outside confirmed pattern and override rules'
            when not is_c_prefix and quantity > 0 and price = 0
                then 'Zero-price positive-quantity merchandise line'
            when is_c_prefix and quantity < 0 and price > 0
                then 'Valid C-prefix merchandise cancellation/return'
            when is_c_prefix
                then 'C-prefix merchandise line with invalid sign or price'
            when invoice_normalized ~ '^[0-9]{6}$' and quantity > 0 and price > 0
                then 'Valid 6-digit numeric merchandise sale'
            else 'Unclassified safety fallback'
        end as classification_reason

    from matched

)

select
    -- Provenance & audit keys
    raw_record_id,
    batch_id,
    source_sheet,
    source_row_number,
    loaded_at_utc,
    source_authority_status,
    exact_duplicate_rank,
    is_exact_duplicate,

    -- Original raw fields (verbatim)
    invoice,
    stock_code,
    description,
    quantity,
    invoice_date,
    price,
    customer_id,
    country,

    -- Separate normalized fields
    invoice_normalized,
    stock_code_normalized,
    description_normalized,
    event_date,

    -- Deterministic classification outputs
    record_class,
    record_subtype,
    classification_status,
    classification_reason,
    stockcode_status,
    matched_rule_id,
    matched_rule_group,

    -- Orthogonal diagnostic & exception flags
    (stockcode_status = 'UNKNOWN') as is_unknown_stockcode,
    (price = 0) as is_zero_price,
    coalesce(stock_code_normalized = 'M' and is_c_prefix and quantity >= 0, false) as is_c_prefix_positive_qty,
    (not is_c_prefix and quantity < 0 and price > 0) as is_unexpected_non_c_neg_qty_priced,
    coalesce(exception_flag_name = 'is_documented_clerical_reversal_note', false) as is_documented_clerical_reversal_note,
    exception_flag_name,
    is_repeated_invoice_stock,
    repeated_invoice_stock_count

from classified

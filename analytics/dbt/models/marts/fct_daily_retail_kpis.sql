{{ config(materialized='table') }}

/*
  Primary Business Mart: Daily Retail KPIs for Online Retail II.
  Grain: one row per calendar date (739 days, 2009-12-01 through 2011-12-09).
  Exposes all eight approved daily business KPIs with exact NUMERIC arithmetic,
  closed-day NULL semantics, and full-day comparability flags.
*/

with calendar as (
    select * from {{ ref('dim_trading_calendar') }}
),

kpi_components as (
    select * from {{ ref('int_online_retail_ii__daily_kpi_components') }}
),

joined as (
    select
        cal.date_day,
        cal.day_of_week,
        cal.day_name,
        cal.is_weekend,
        cal.is_expected_trading_day,
        cal.is_special_trading_saturday,
        cal.closure_status,
        cal.closure_verification,
        cal.closure_reason,
        cal.is_partial_boundary_day,
        cal.is_full_day_comparable,
        kpi.batch_id as source_batch_id,
        coalesce(kpi.total_staged_record_count, 0::bigint)::bigint as source_staged_record_count,
        kpi.gross_merchandise_sales as raw_gross_merchandise_sales,
        kpi.return_value as raw_return_value,
        kpi.invoice_count as raw_invoice_count,
        kpi.transaction_line_count as raw_transaction_line_count,
        kpi.gross_quantity_sold as raw_gross_quantity_sold,
        kpi.returned_quantity as raw_returned_quantity,
        kpi.average_invoice_value as raw_average_invoice_value
    from calendar as cal
    left join kpi_components as kpi
        on cal.date_day = kpi.event_date
)

select
    date_day,
    case
        when is_expected_trading_day and source_staged_record_count > 0
            then raw_gross_merchandise_sales::numeric(18, 3)
        else null::numeric(18, 3)
    end as gross_merchandise_sales,
    case
        when is_expected_trading_day and source_staged_record_count > 0
            then (raw_gross_merchandise_sales - raw_return_value)::numeric(18, 3)
        else null::numeric(18, 3)
    end as net_merchandise_sales,
    case
        when is_expected_trading_day and source_staged_record_count > 0
            then raw_invoice_count::bigint
        else null::bigint
    end as invoice_count,
    case
        when is_expected_trading_day and source_staged_record_count > 0
            then raw_transaction_line_count::bigint
        else null::bigint
    end as transaction_line_count,
    case
        when is_expected_trading_day and source_staged_record_count > 0
            then raw_gross_quantity_sold::bigint
        else null::bigint
    end as gross_quantity_sold,
    case
        when is_expected_trading_day and source_staged_record_count > 0
            then raw_returned_quantity::bigint
        else null::bigint
    end as returned_quantity,
    case
        when is_expected_trading_day and source_staged_record_count > 0
            then raw_average_invoice_value::numeric(18, 6)
        else null::numeric(18, 6)
    end as average_invoice_value,
    case
        when is_expected_trading_day
            and source_staged_record_count > 0
            and coalesce(raw_gross_quantity_sold, 0) > 0
            then (raw_gross_merchandise_sales / raw_gross_quantity_sold::numeric)::numeric(18, 6)
        else null::numeric(18, 6)
    end as average_selling_price,
    case
        when is_expected_trading_day and source_staged_record_count > 0
            then raw_return_value::numeric(18, 3)
        else null::numeric(18, 3)
    end as return_value,
    case
        when not is_expected_trading_day and source_staged_record_count > 0 then 'UNEXPECTED_ACTIVITY'
        when not is_expected_trading_day then 'CLOSED'
        when source_staged_record_count = 0 then 'MISSING_BATCH'
        when raw_transaction_line_count = 0 then 'VALID_EMPTY_DAY'
        when is_partial_boundary_day then 'PARTIAL_BOUNDARY_DAY'
        else 'ACTIVE_TRADING_DAY'
    end as day_activity_status,
    day_of_week,
    day_name,
    is_weekend,
    is_expected_trading_day,
    is_special_trading_saturday,
    closure_status,
    closure_verification,
    closure_reason,
    is_partial_boundary_day,
    is_full_day_comparable,
    source_batch_id,
    source_staged_record_count
from joined
order by date_day

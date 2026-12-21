{{ config(materialized='table') }}

/*
  Mart Dimension: Trading Calendar for Online Retail II (2009-12-01 through 2011-12-09).
  Grain: one row per calendar date (739 days total).
  Combines a deterministic PostgreSQL generate_series spine with the authoritative
  calendar exceptions seed (docs/dataset_contract.md Section 9).
*/

with date_spine as (
    select
        gs::date as date_day
    from generate_series(
        date '2009-12-01',
        date '2011-12-09',
        interval '1 day'
    ) as gs
),

exceptions as (
    select
        date_day,
        closure_status,
        closure_verification,
        closure_reason,
        is_expected_trading_day,
        is_special_trading_saturday,
        is_partial_boundary_day,
        is_full_day_comparable
    from {{ ref('trading_calendar_exceptions') }}
)

select
    d.date_day,
    extract(isodow from d.date_day)::integer as day_of_week,
    trim(to_char(d.date_day, 'Day')) as day_name,
    (extract(isodow from d.date_day) in (6, 7)) as is_weekend,
    (extract(isodow from d.date_day) = 6) as is_saturday,
    coalesce(
        e.is_expected_trading_day,
        not (extract(isodow from d.date_day) = 6)
    ) as is_expected_trading_day,
    coalesce(e.is_special_trading_saturday, false) as is_special_trading_saturday,
    coalesce(
        e.closure_status,
        case
            when extract(isodow from d.date_day) = 6 then 'NON_TRADING_SATURDAY'
            else 'EXPECTED_TRADING_DAY'
        end
    ) as closure_status,
    coalesce(e.closure_verification, 'NONE') as closure_verification,
    e.closure_reason,
    coalesce(e.is_partial_boundary_day, false) as is_partial_boundary_day,
    coalesce(
        e.is_full_day_comparable,
        not (extract(isodow from d.date_day) = 6)
    ) as is_full_day_comparable
from date_spine as d
left join exceptions as e
    on d.date_day = e.date_day
order by d.date_day

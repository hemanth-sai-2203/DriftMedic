-- Fail unless 2011-12-09 is the sole partial boundary day, marked PARTIAL_BOUNDARY_DAY, and not full-day comparable.
with partial_days as (
    select date_day, closure_status, is_expected_trading_day, is_full_day_comparable
    from {{ ref('dim_trading_calendar') }}
    where is_partial_boundary_day
)
select 'partial_boundary_mismatch' as failure_reason
where (select count(*) from partial_days) <> 1
   or (
       select count(*)
       from partial_days
       where date_day = date '2011-12-09'
         and closure_status = 'PARTIAL_BOUNDARY_DAY'
         and is_expected_trading_day
         and not is_full_day_comparable
   ) <> 1

-- Fail unless 2009-12-05 is the sole special trading Saturday and is expected & full-day comparable.
with special_sats as (
    select date_day, closure_status, is_expected_trading_day, is_full_day_comparable
    from {{ ref('dim_trading_calendar') }}
    where is_special_trading_saturday
)
select 'count_mismatch' as failure_reason
where (select count(*) from special_sats) <> 1
   or (select count(*) from special_sats where date_day = date '2009-12-05' and is_expected_trading_day and is_full_day_comparable) <> 1

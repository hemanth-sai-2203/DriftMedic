-- Fail unless confirmed UK bank holidays (17) and inferred closures (14) are strictly distinguishable.
with counts as (
    select
        count(*) filter (where closure_status = 'CONFIRMED_BANK_HOLIDAY' and closure_verification = 'STATUTORY_VERIFIED') as confirmed_holidays,
        count(*) filter (where closure_status = 'INFERRED_HOLIDAY_CLOSURE' and closure_verification = 'INFERRED_FROM_DATA') as inferred_closures,
        count(*) filter (where closure_status = 'NON_TRADING_SATURDAY') as non_trading_saturdays,
        count(*) filter (where closure_status = 'EXPECTED_TRADING_DAY') as regular_trading_days
    from {{ ref('dim_trading_calendar') }}
)
select *
from counts
where confirmed_holidays <> 17
   or inferred_closures <> 14
   or non_trading_saturdays <> 104
   or regular_trading_days <> 602

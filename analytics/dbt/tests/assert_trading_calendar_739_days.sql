-- Fail unless dim_trading_calendar has exactly 739 days spanning 2009-12-01..2011-12-09.
with stats as (
    select
        count(*) as total_days,
        min(date_day) as min_date,
        max(date_day) as max_date
    from {{ ref('dim_trading_calendar') }}
)
select *
from stats
where total_days <> 739
   or min_date <> date '2009-12-01'
   or max_date <> date '2011-12-09'

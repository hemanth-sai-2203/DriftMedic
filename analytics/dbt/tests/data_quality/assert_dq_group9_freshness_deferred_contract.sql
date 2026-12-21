-- Group 9 Simulated Freshness Deferral Contract
-- Ensures exactly one Group 9 row exists and remains strictly DEFERRED with NULL values.

with g9 as (
    select
        count(*) as g9_count,
        count(*) filter (
            where measurement_status = 'DEFERRED'
              and comparison_status = 'DEFERRED'
              and baseline_category = 'DEFERRED_CAPABILITY'
              and measurement_scope = 'DEFERRED'
              and observed_value is null
              and denominator is null
              and observed_rate is null
              and expected_baseline_value is null
        ) as valid_g9_count
    from {{ ref('int_online_retail_ii__dq_baseline') }}
    where metric_group_number = 9
)
select *
from g9
where g9_count <> 1
   or valid_g9_count <> 1

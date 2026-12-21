-- Baseline Model Consistency Invariants
-- Verifies 9 metric groups, Groups 1-8 MEASURED, Group 9 DEFERRED, zero duplicate keys,
-- exact PostgreSQL NUMERIC column types, documented descriptions/scopes,
-- and zero BASELINE_DEVIATION on the approved snapshot.

with summary as (
    select
        count(*) as total_rows,
        count(distinct (metric_group, metric_name, measurement_scope, source_batch_id)) as distinct_keys,
        count(distinct metric_group_number) as distinct_groups,
        count(distinct metric_group_number) filter (where metric_group_number between 1 and 8 and measurement_status = 'MEASURED') as measured_groups_1_to_8,
        count(*) filter (where metric_group_number = 9 and measurement_status = 'DEFERRED') as deferred_g9_rows,
        count(*) filter (where comparison_status = 'BASELINE_DEVIATION') as deviation_rows,
        count(*) filter (where baseline_category = 'EMPIRICAL_CHARACTERISTIC' and comparison_status <> 'INFORMATIONAL') as mislabeled_informational,
        count(*) filter (where metric_description is null or btrim(metric_description) = '' or measurement_scope is null or btrim(measurement_scope) = '') as missing_docs
    from {{ ref('int_online_retail_ii__dq_baseline') }}
),
numeric_types as (
    select count(*) as valid_numeric_cols
    from information_schema.columns
    where table_schema = 'intermediate'
      and table_name = 'int_online_retail_ii__dq_baseline'
      and column_name in ('observed_value', 'denominator', 'observed_rate', 'expected_baseline_value')
      and data_type = 'numeric'
)
select s.*, nt.valid_numeric_cols
from summary s
cross join numeric_types nt
where s.total_rows <> s.distinct_keys
   or s.distinct_groups <> 9
   or s.measured_groups_1_to_8 <> 8
   or s.deferred_g9_rows <> 1
   or s.deviation_rows <> 0
   or s.mislabeled_informational <> 0
   or s.missing_docs <> 0
   or nt.valid_numeric_cols <> 4

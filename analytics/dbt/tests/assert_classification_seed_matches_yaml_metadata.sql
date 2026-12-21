-- Test 10: Classification seed matches the approved YAML SHA-256 and has no rule conflicts.
with meta_sha as (
    select meta_value as yaml_sha256
    from {{ ref('stockcode_classification_meta') }}
    where meta_key = 'yaml_sha256'
),
meta_counts as (
    select meta_value::integer as expected_total
    from {{ ref('stockcode_classification_meta') }}
    where meta_key = 'total_rules'
),
sha_mismatch as (
    select 'yaml_sha256_mismatch' as failure_type, coalesce(yaml_sha256, '<MISSING>') as detail
    from meta_sha
    where yaml_sha256 <> '{{ var("expected_classification_yaml_sha256") }}'
    union all
    select 'yaml_sha256_missing' as failure_type, 'stockcode_classification_meta' as detail
    where not exists (select 1 from meta_sha)
),
rule_count_mismatch as (
    select 'total_rules_mismatch' as failure_type, (select count(*) from {{ ref('stockcode_classification_rules') }})::text as detail
    from meta_counts
    where expected_total <> (select count(*) from {{ ref('stockcode_classification_rules') }})
),
dup_match_key as (
    select 'duplicate_match_key' as failure_type, match_type || ':' || match_value as detail
    from {{ ref('stockcode_classification_rules') }}
    group by match_type, match_value
    having count(*) > 1
),
prefix_overlap as (
    select 'overlapping_prefixes' as failure_type, p1.match_value || ' vs ' || p2.match_value as detail
    from {{ ref('stockcode_classification_rules') }} p1
    join {{ ref('stockcode_classification_rules') }} p2
        on p1.match_type = 'PREFIX'
       and p2.match_type = 'PREFIX'
       and p1.match_value < p2.match_value
       and (starts_with(p1.match_value, p2.match_value) or starts_with(p2.match_value, p1.match_value))
)
select * from sha_mismatch
union all
select * from rule_count_mismatch
union all
select * from dup_match_key
union all
select * from prefix_overlap

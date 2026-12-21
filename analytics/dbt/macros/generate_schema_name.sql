{% macro generate_schema_name(custom_schema_name, node) -%}
    {#
      DriftMedic reserves exact warehouse schema names in 001_warehouse_schema.sql
      (ops, raw, staging, intermediate, marts). Avoid dbt's default prefixing
      (e.g., public_staging / dev_staging). Environment isolation is handled via
      separate databases or Neon copy-on-write branches rather than schema prefixes.
    #}
    {%- if custom_schema_name is none -%}
        {{ target.schema }}
    {%- else -%}
        {{ custom_schema_name | trim }}
    {%- endif -%}
{%- endmacro %}

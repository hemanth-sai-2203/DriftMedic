"""Focused unit tests for Official Phase 13 dbt Jinja resolution & SQLGlot parsing."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from analytics.lineage.column_lineage import extract_model_column_lineage
from analytics.lineage.dbt_resolver import SourceMetadata, resolve_dbt_jinja
from analytics.lineage.models import EvidenceKind, MappingType
from analytics.lineage.sql_parser import parse_sql_model


def test_dbt_jinja_ref_source_var_and_unsupported_diagnostics() -> None:
    sources = {
        ("raw_s", "orders"): SourceMetadata("raw_s", "orders", "raw", ("id", "amount"))
    }
    raw_sql = (
        "{{ config(materialized='table') }}\n"
        "select id, amount from {{ source('raw_s', 'orders') }} "
        "where dt >= '{{ var(\"cutoff\") }}' "
        "{{ some_custom_macro(1) }}"
    )
    resolved, refs, srcs, diags = resolve_dbt_jinja(
        model_name="m_test",
        raw_sql=raw_sql,
        dbt_vars={"cutoff": "2020-01-01"},
        sources=sources,
    )
    assert "raw.orders" in resolved
    assert "2020-01-01" in resolved
    assert srcs == (("raw_s", "orders"),)
    assert refs == ()
    assert any(d.code == "UNSUPPORTED_JINJA_CONSTRUCT" for d in diags)

    _, refs2, _, diags2 = resolve_dbt_jinja(
        model_name="m_ref",
        raw_sql="select * from {{ ref('stg_orders') }} where dt = '{{ var(\"missing\") }}'",
        dbt_vars={},
        sources={},
    )
    assert refs2 == ("stg_orders",)
    assert any(d.code == "UNRESOLVED_DBT_VAR" for d in diags2)


def test_sql_parser_valid_and_invalid_sql() -> None:
    parsed = parse_sql_model(
        model_name="m_ok",
        sql=(
            "with c as (select o.id, o.qty * o.price as rev "
            "from raw.orders o join dim_prod p on o.pid = p.pid where o.qty > 0) "
            "select id, sum(rev) as total_rev from c group by id"
        ),
    )
    assert parsed.ast is not None
    assert parsed.parse_error is None
    assert parsed.has_join is True
    assert parsed.has_filter is True
    assert parsed.has_aggregation is True
    assert "raw.orders" in parsed.referenced_tables
    assert "dim_prod" in parsed.referenced_tables

    bad = parse_sql_model(model_name="m_bad", sql="SELECT FROM WHERE ((")
    assert bad.ast is None
    assert any(d.code == "SQL_PARSE_ERROR" for d in bad.diagnostics)

    empty = parse_sql_model(model_name="m_empty", sql="   ")
    assert empty.ast is None
    assert any(d.code == "EMPTY_SQL" for d in empty.diagnostics)


def test_column_lineage_expressions_ctes_subqueries_and_wildcards() -> None:
    sql = """
    with base as (
        select
            o.order_id as oid,
            o.qty,
            o.price,
            o.qty * o.price as line_total
        from (select order_id, qty, price from raw.orders) o
    )
    select
        oid,
        qty,
        sum(line_total) as total_rev
    from base
    group by oid, qty
    """
    parsed = parse_sql_model(model_name="m_expr", sql=sql)
    assert parsed.ast is not None
    ext = extract_model_column_lineage(
        model_name="m_expr",
        ast=parsed.ast,
        known_relations={"source:raw.orders": ("order_id", "qty", "price")},
        relation_lookup={"raw.orders": "source:raw.orders", "orders": "source:raw.orders"},
    )
    assert ext.partial is False
    assert set(ext.output_columns) == {"oid", "qty", "total_rev"}
    total_deps = [d for d in ext.dependencies if d.output_column == "total_rev"]
    assert {(d.source_relation, d.source_column) for d in total_deps} == {
        ("source:raw.orders", "qty"),
        ("source:raw.orders", "price"),
    }
    assert all(d.mapping_type == MappingType.AGGREGATION for d in total_deps)

    # Unresolvable wildcard flags PARTIALLY_RESOLVED
    wc = parse_sql_model(model_name="m_wc", sql="select * from unknown_tbl")
    assert wc.ast is not None
    ext_wc = extract_model_column_lineage(
        model_name="m_wc", ast=wc.ast, known_relations={}, relation_lookup={}
    )
    assert ext_wc.partial is True
    assert any(d.code == "WILDCARD_UNRESOLVED" and d.evidence_kind == EvidenceKind.PARTIALLY_RESOLVED for d in ext_wc.diagnostics)

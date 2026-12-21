"""SQLGlot AST-based recursive column-level lineage extraction."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlglot import exp

from analytics.lineage.models import (
    Diagnostic,
    DiagnosticSeverity,
    EvidenceKind,
    MappingType,
)


@dataclass(frozen=True)
class ExtractedColumnDep:
    output_column: str
    source_relation: str | None  # relation node_id or raw name
    source_column: str | None
    mapping_type: MappingType
    evidence_kind: EvidenceKind
    expression_sql: str | None


@dataclass(frozen=True)
class ModelLineageExtraction:
    model_name: str
    output_columns: tuple[str, ...]
    dependencies: tuple[ExtractedColumnDep, ...]
    diagnostics: tuple[Diagnostic, ...]
    partial: bool


def _classify_expr(expr: exp.Expression, dep_count: int) -> MappingType:
    if isinstance(expr, exp.Column):
        return MappingType.DIRECT
    if isinstance(expr, exp.Alias) and isinstance(expr.this, exp.Column):
        return MappingType.DIRECT
    if any(True for _ in expr.find_all(exp.AggFunc)):
        return MappingType.AGGREGATION
    if dep_count > 1:
        return MappingType.MULTI_INPUT
    return MappingType.DERIVED


def _unwrap_expr(expr: exp.Expression) -> tuple[str | None, exp.Expression]:
    if isinstance(expr, exp.Alias):
        return expr.alias, expr.this
    if isinstance(expr, exp.Column):
        return expr.name, expr
    return None, expr


def _collect_columns(expr: exp.Expression) -> list[exp.Column]:
    return [c for c in expr.find_all(exp.Column) if c.name]


def _resolve_from_sources(
    select_node: exp.Select,
    *,
    cte_schemas: dict[str, dict[str, list[ExtractedColumnDep]]],
    known_relations: dict[str, tuple[str, ...]],
    relation_lookup: dict[str, str],
    model_name: str,
    diagnostics: list[Diagnostic],
) -> tuple[dict[str, tuple[str, bool, str]], list[str]]:
    """Map alias -> (canonical_name, is_cte, node_id_or_name) and list of sources in order."""
    scope: dict[str, tuple[str, bool, str]] = {}
    ordered_aliases: list[str] = []

    def _register(source_expr: exp.Expression | None) -> None:
        if source_expr is None:
            return
        if isinstance(source_expr, exp.Table):
            raw_name = f"{source_expr.db}.{source_expr.name}" if source_expr.db else source_expr.name
            alias = source_expr.alias or source_expr.name
            lower_raw = raw_name.lower()
            lower_name = source_expr.name.lower()
            if not source_expr.db and lower_name in cte_schemas:
                scope[alias.lower()] = (lower_name, True, lower_name)
                ordered_aliases.append(alias.lower())
            elif lower_raw in relation_lookup:
                scope[alias.lower()] = (relation_lookup[lower_raw], False, relation_lookup[lower_raw])
                ordered_aliases.append(alias.lower())
            elif lower_name in relation_lookup:
                scope[alias.lower()] = (relation_lookup[lower_name], False, relation_lookup[lower_name])
                ordered_aliases.append(alias.lower())
            else:
                scope[alias.lower()] = (raw_name, False, raw_name)
                ordered_aliases.append(alias.lower())
        elif isinstance(source_expr, exp.Subquery):
            alias = source_expr.alias or f"__subq_{len(ordered_aliases)}"
            sub_map = _extract_query_lineage(
                source_expr.this,
                cte_schemas=cte_schemas,
                known_relations=known_relations,
                relation_lookup=relation_lookup,
                model_name=model_name,
                diagnostics=diagnostics,
            )
            sub_key = f"__subq_{id(source_expr)}"
            cte_schemas[sub_key] = sub_map
            scope[alias.lower()] = (sub_key, True, sub_key)
            ordered_aliases.append(alias.lower())
        elif isinstance(source_expr, exp.TableFromRows) or isinstance(source_expr, exp.Anonymous):
            # e.g., generate_series(...) AS gs
            alias = source_expr.alias or "generated"
            scope[alias.lower()] = ("__generated__", False, "__generated__")
            ordered_aliases.append(alias.lower())
            diagnostics.append(
                Diagnostic(
                    model_name=model_name,
                    severity=DiagnosticSeverity.INFO,
                    evidence_kind=EvidenceKind.SQL_PARSED,
                    code="TABLE_VALUED_FUNCTION",
                    message=f"Table-valued function source '{alias}' produces synthetic/generated rows.",
                    detail=source_expr.sql(dialect="postgres")[:120],
                )
            )
        elif hasattr(source_expr, "this") and isinstance(source_expr.this, exp.Anonymous):
            alias = source_expr.alias or "generated"
            scope[alias.lower()] = ("__generated__", False, "__generated__")
            ordered_aliases.append(alias.lower())

    from_clause = select_node.args.get("from_") or select_node.args.get("from")
    if from_clause is not None:
        _register(from_clause.this)
    for join in select_node.args.get("joins") or []:
        _register(join.this)
    return scope, ordered_aliases


def _resolve_col_origin(
    col: exp.Column,
    *,
    scope: dict[str, tuple[str, bool, str]],
    ordered_aliases: list[str],
    cte_schemas: dict[str, dict[str, list[ExtractedColumnDep]]],
    known_relations: dict[str, tuple[str, ...]],
) -> list[tuple[str | None, str | None, EvidenceKind]]:
    """Trace a column reference inside a SELECT expression back to upstream (relation, col)."""
    cname = col.name
    qualifier = col.table.lower() if col.table else None

    target_entries: list[tuple[str, bool, str]] = []
    if qualifier and qualifier in scope:
        target_entries = [scope[qualifier]]
    elif len(ordered_aliases) == 1:
        target_entries = [scope[ordered_aliases[0]]]
    else:
        # Unqualified column with multiple tables: search known schemas
        for alias in ordered_aliases:
            canon, is_cte, nid = scope[alias]
            if is_cte and cname.lower() in cte_schemas.get(canon, {}):
                target_entries = [(canon, True, nid)]
                break
            if not is_cte and cname.lower() in {c.lower() for c in known_relations.get(nid, ())}:
                target_entries = [(canon, False, nid)]
                break

    if not target_entries:
        return [(None, cname, EvidenceKind.UNRESOLVED)]

    canon, is_cte, nid = target_entries[0]
    if canon == "__generated__":
        return [(None, None, EvidenceKind.SQL_PARSED)]
    if is_cte:
        upstream_deps = cte_schemas.get(canon, {}).get(cname.lower())
        if upstream_deps:
            return [(d.source_relation, d.source_column, d.evidence_kind) for d in upstream_deps]
        return [(None, cname, EvidenceKind.PARTIALLY_RESOLVED)]
    return [(nid, cname, EvidenceKind.SQL_PARSED)]


def _extract_select_lineage(
    select_node: exp.Select,
    *,
    cte_schemas: dict[str, dict[str, list[ExtractedColumnDep]]],
    known_relations: dict[str, tuple[str, ...]],
    relation_lookup: dict[str, str],
    model_name: str,
    diagnostics: list[Diagnostic],
) -> dict[str, list[ExtractedColumnDep]]:
    scope, ordered_aliases = _resolve_from_sources(
        select_node,
        cte_schemas=cte_schemas,
        known_relations=known_relations,
        relation_lookup=relation_lookup,
        model_name=model_name,
        diagnostics=diagnostics,
    )
    out: dict[str, list[ExtractedColumnDep]] = {}

    for proj in select_node.expressions:
        # Handle SELECT * or alias.*
        if isinstance(proj, exp.Star) or (
            isinstance(proj, exp.Column) and isinstance(proj.this, exp.Star)
        ):
            qual = proj.table.lower() if isinstance(proj, exp.Column) and proj.table else None
            target_aliases = [qual] if qual and qual in scope else ordered_aliases
            expanded_any = False
            for alias in target_aliases:
                canon, is_cte, nid = scope[alias]
                if is_cte:
                    for col_key, deps in cte_schemas.get(canon, {}).items():
                        expanded_any = True
                        out_name = deps[0].output_column if deps else col_key
                        out[col_key] = [
                            ExtractedColumnDep(
                                output_column=out_name,
                                source_relation=d.source_relation,
                                source_column=d.source_column,
                                mapping_type=MappingType.WILDCARD_EXPANDED,
                                evidence_kind=d.evidence_kind,
                                expression_sql="*",
                            )
                            for d in deps
                        ]
                else:
                    cols = known_relations.get(nid, ())
                    for cname in cols:
                        expanded_any = True
                        out[cname.lower()] = [
                            ExtractedColumnDep(
                                output_column=cname,
                                source_relation=nid,
                                source_column=cname,
                                mapping_type=MappingType.WILDCARD_EXPANDED,
                                evidence_kind=EvidenceKind.SQL_PARSED,
                                expression_sql="*",
                            )
                        ]
            if not expanded_any:
                diagnostics.append(
                    Diagnostic(
                        model_name=model_name,
                        severity=DiagnosticSeverity.WARNING,
                        evidence_kind=EvidenceKind.PARTIALLY_RESOLVED,
                        code="WILDCARD_UNRESOLVED",
                        message=f"Could not expand wildcard projection '{proj.sql(dialect='postgres')}'.",
                    )
                )
            continue

        out_name, inner = _unwrap_expr(proj)
        if not out_name:
            out_name = proj.alias or proj.sql(dialect="postgres")[:40]
        expr_sql = inner.sql(dialect="postgres")
        if len(expr_sql) > 160:
            expr_sql = expr_sql[:157] + "..."

        col_refs = _collect_columns(inner)
        if not col_refs:
            # Constant / literal / COUNT(*) expression
            mtype = MappingType.AGGREGATION if any(True for _ in inner.find_all(exp.AggFunc)) else MappingType.DERIVED
            out[out_name.lower()] = [
                ExtractedColumnDep(
                    output_column=out_name,
                    source_relation=None,
                    source_column=None,
                    mapping_type=mtype,
                    evidence_kind=EvidenceKind.SQL_PARSED,
                    expression_sql=expr_sql,
                )
            ]
            continue

        resolved_pairs: list[tuple[str | None, str | None, EvidenceKind]] = []
        seen_pair: set[tuple[str | None, str | None]] = set()
        for cref in col_refs:
            for orig in _resolve_col_origin(
                cref,
                scope=scope,
                ordered_aliases=ordered_aliases,
                cte_schemas=cte_schemas,
                known_relations=known_relations,
            ):
                key = (orig[0], orig[1])
                if key not in seen_pair:
                    seen_pair.add(key)
                    resolved_pairs.append(orig)

        mtype = _classify_expr(proj, len(resolved_pairs))
        out[out_name.lower()] = [
            ExtractedColumnDep(
                output_column=out_name,
                source_relation=srel,
                source_column=scol,
                mapping_type=mtype,
                evidence_kind=ekind,
                expression_sql=expr_sql,
            )
            for srel, scol, ekind in resolved_pairs
        ]

    return out


def _extract_query_lineage(
    query: exp.Expression,
    *,
    cte_schemas: dict[str, dict[str, list[ExtractedColumnDep]]],
    known_relations: dict[str, tuple[str, ...]],
    relation_lookup: dict[str, str],
    model_name: str,
    diagnostics: list[Diagnostic],
) -> dict[str, list[ExtractedColumnDep]]:
    if isinstance(query, exp.Union):
        left_map = _extract_query_lineage(
            query.this,
            cte_schemas=cte_schemas,
            known_relations=known_relations,
            relation_lookup=relation_lookup,
            model_name=model_name,
            diagnostics=diagnostics,
        )
        right_map = _extract_query_lineage(
            query.expression,
            cte_schemas=cte_schemas,
            known_relations=known_relations,
            relation_lookup=relation_lookup,
            model_name=model_name,
            diagnostics=diagnostics,
        )
        merged: dict[str, list[ExtractedColumnDep]] = {k: list(v) for k, v in left_map.items()}
        for k, deps in right_map.items():
            if k in merged:
                existing = {(d.source_relation, d.source_column) for d in merged[k]}
                for d in deps:
                    if (d.source_relation, d.source_column) not in existing:
                        merged[k].append(d)
            else:
                merged[k] = list(deps)
        return merged
    if isinstance(query, exp.Subquery):
        return _extract_query_lineage(
            query.this,
            cte_schemas=cte_schemas,
            known_relations=known_relations,
            relation_lookup=relation_lookup,
            model_name=model_name,
            diagnostics=diagnostics,
        )
    if isinstance(query, exp.Select):
        return _extract_select_lineage(
            query,
            cte_schemas=cte_schemas,
            known_relations=known_relations,
            relation_lookup=relation_lookup,
            model_name=model_name,
            diagnostics=diagnostics,
        )
    diagnostics.append(
        Diagnostic(
            model_name=model_name,
            severity=DiagnosticSeverity.WARNING,
            evidence_kind=EvidenceKind.UNSUPPORTED,
            code="UNSUPPORTED_QUERY_NODE",
            message=f"Unsupported SQL AST node '{type(query).__name__}' in column lineage extraction.",
        )
    )
    return {}


def extract_model_column_lineage(
    *,
    model_name: str,
    ast: exp.Expression,
    known_relations: dict[str, tuple[str, ...]],
    relation_lookup: dict[str, str],
) -> ModelLineageExtraction:
    """Extract column-level lineage across CTEs, subqueries, joins, and UNIONs."""
    diagnostics: list[Diagnostic] = []
    cte_schemas: dict[str, dict[str, list[ExtractedColumnDep]]] = {}

    with_clause = ast.args.get("with_") or ast.args.get("with")
    if with_clause is not None:
        for cte in with_clause.expressions:
            cte_name = cte.alias.lower()
            if not cte_name:
                continue
            cte_schemas[cte_name] = _extract_query_lineage(
                cte.this,
                cte_schemas=cte_schemas,
                known_relations=known_relations,
                relation_lookup=relation_lookup,
                model_name=model_name,
                diagnostics=diagnostics,
            )

    final_map = _extract_query_lineage(
        ast,
        cte_schemas=cte_schemas,
        known_relations=known_relations,
        relation_lookup=relation_lookup,
        model_name=model_name,
        diagnostics=diagnostics,
    )

    output_cols: list[str] = []
    all_deps: list[ExtractedColumnDep] = []
    partial = any(
        d.evidence_kind in (EvidenceKind.UNRESOLVED, EvidenceKind.PARTIALLY_RESOLVED, EvidenceKind.UNSUPPORTED)
        for d in diagnostics
    )
    for col_key in final_map:
        deps = final_map[col_key]
        if not deps:
            continue
        output_cols.append(deps[0].output_column)
        for d in deps:
            if d.evidence_kind in (EvidenceKind.UNRESOLVED, EvidenceKind.PARTIALLY_RESOLVED):
                partial = True
            all_deps.append(d)

    return ModelLineageExtraction(
        model_name=model_name,
        output_columns=tuple(output_cols),
        dependencies=tuple(all_deps),
        diagnostics=tuple(diagnostics),
        partial=partial,
    )

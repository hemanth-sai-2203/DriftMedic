"""SQLGlot-based SQL parsing and AST normalization."""

from __future__ import annotations

from dataclasses import dataclass

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError

from analytics.lineage.models import Diagnostic, DiagnosticSeverity, EvidenceKind


@dataclass(frozen=True)
class ParsedSQLModel:
    model_name: str
    dialect: str
    ast: exp.Expression | None
    parse_error: str | None
    referenced_tables: tuple[str, ...]
    cte_names: tuple[str, ...]
    has_join: bool
    has_filter: bool
    has_aggregation: bool
    diagnostics: tuple[Diagnostic, ...]


def get_sqlglot_version() -> str:
    return getattr(sqlglot, "__version__", "unknown")


def parse_sql_model(
    *,
    model_name: str,
    sql: str,
    dialect: str = "postgres",
) -> ParsedSQLModel:
    """Parse preprocessed SQL into a SQLGlot AST with explicit failure diagnostics."""
    if not sql or not sql.strip():
        diag = Diagnostic(
            model_name=model_name,
            severity=DiagnosticSeverity.ERROR,
            evidence_kind=EvidenceKind.UNRESOLVED,
            code="EMPTY_SQL",
            message="Model SQL is empty after dbt Jinja preprocessing.",
        )
        return ParsedSQLModel(
            model_name=model_name,
            dialect=dialect,
            ast=None,
            parse_error=diag.message,
            referenced_tables=(),
            cte_names=(),
            has_join=False,
            has_filter=False,
            has_aggregation=False,
            diagnostics=(diag,),
        )

    try:
        ast = sqlglot.parse_one(sql, read=dialect)
    except ParseError as exc:
        diag = Diagnostic(
            model_name=model_name,
            severity=DiagnosticSeverity.ERROR,
            evidence_kind=EvidenceKind.UNRESOLVED,
            code="SQL_PARSE_ERROR",
            message=f"SQLGlot failed to parse model SQL ({dialect}).",
            detail=str(exc)[:300],
        )
        return ParsedSQLModel(
            model_name=model_name,
            dialect=dialect,
            ast=None,
            parse_error=str(exc),
            referenced_tables=(),
            cte_names=(),
            has_join=False,
            has_filter=False,
            has_aggregation=False,
            diagnostics=(diag,),
        )

    cte_names = tuple(cte.alias for cte in ast.find_all(exp.CTE) if cte.alias)
    cte_set = {c.lower() for c in cte_names}

    refs: list[str] = []
    for tbl in ast.find_all(exp.Table):
        name = tbl.name
        if not name:
            continue
        if not tbl.db and name.lower() in cte_set:
            continue
        qualified = f"{tbl.db}.{name}" if tbl.db else name
        refs.append(qualified)

    has_join = any(True for _ in ast.find_all(exp.Join))
    has_filter = any(True for _ in ast.find_all(exp.Where))
    has_agg = any(True for _ in ast.find_all(exp.AggFunc))

    return ParsedSQLModel(
        model_name=model_name,
        dialect=dialect,
        ast=ast,
        parse_error=None,
        referenced_tables=tuple(dict.fromkeys(refs)),
        cte_names=cte_names,
        has_join=has_join,
        has_filter=has_filter,
        has_aggregation=has_agg,
        diagnostics=(),
    )

"""Typed models for Official Phase 13 SQL Analysis, Column Lineage & Blast Radius."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any


class EvidenceKind(str, Enum):
    """Explicit epistemic classification of every extracted lineage edge or diagnostic."""

    SQL_PARSED = "SQL_PARSED"
    DBT_METADATA = "DBT_METADATA"
    PARTIALLY_RESOLVED = "PARTIALLY_RESOLVED"
    UNRESOLVED = "UNRESOLVED"
    UNSUPPORTED = "UNSUPPORTED"


class MappingType(str, Enum):
    """Column-level derivation classification."""

    DIRECT = "DIRECT"
    DERIVED = "DERIVED"
    MULTI_INPUT = "MULTI_INPUT"
    AGGREGATION = "AGGREGATION"
    JOIN_DEPENDENCY = "JOIN_DEPENDENCY"
    WILDCARD_EXPANDED = "WILDCARD_EXPANDED"
    WILDCARD_UNRESOLVED = "WILDCARD_UNRESOLVED"
    UNRESOLVED = "UNRESOLVED"


class DiagnosticSeverity(str, Enum):
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"


@dataclass(frozen=True)
class Diagnostic:
    model_name: str
    severity: DiagnosticSeverity
    evidence_kind: EvidenceKind
    code: str
    message: str
    detail: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "model_name": self.model_name,
            "severity": self.severity.value,
            "evidence_kind": self.evidence_kind.value,
            "code": self.code,
            "message": self.message,
            "detail": self.detail,
        }


@dataclass(frozen=True)
class ModelNode:
    node_id: str  # e.g. "model:fct_daily_retail_kpis" | "source:raw.online_retail_ii" | "seed:trading_calendar_exceptions"
    name: str
    node_type: str  # "source" | "seed" | "model"
    layer: str  # "raw" | "ops" | "seed" | "staging" | "intermediate" | "marts" | "unknown"
    path: str | None
    materialization: str | None
    parse_status: str  # "PARSED" | "PARTIAL" | "FAILED" | "METADATA_ONLY"
    columns: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["columns"] = list(self.columns)
        return d


@dataclass(frozen=True)
class ColumnNode:
    node_id: str  # e.g. "col:model:fct_daily_retail_kpis.gross_merchandise_sales"
    relation_node_id: str
    relation_name: str
    column_name: str
    evidence_kind: EvidenceKind

    def to_dict(self) -> dict[str, Any]:
        return {
            "node_id": self.node_id,
            "relation_node_id": self.relation_node_id,
            "relation_name": self.relation_name,
            "column_name": self.column_name,
            "evidence_kind": self.evidence_kind.value,
        }


@dataclass(frozen=True)
class ModelEdge:
    source_id: str
    target_id: str
    relation_kind: str  # "ref" | "source" | "seed" | "sql_table"
    evidence_kind: EvidenceKind

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_id": self.source_id,
            "target_id": self.target_id,
            "relation_kind": self.relation_kind,
            "evidence_kind": self.evidence_kind.value,
        }


@dataclass(frozen=True)
class ColumnEdge:
    source_col_id: str
    target_col_id: str
    model_name: str
    mapping_type: MappingType
    evidence_kind: EvidenceKind
    expression_sql: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_col_id": self.source_col_id,
            "target_col_id": self.target_col_id,
            "model_name": self.model_name,
            "mapping_type": self.mapping_type.value,
            "evidence_kind": self.evidence_kind.value,
            "expression_sql": self.expression_sql,
        }


@dataclass(frozen=True)
class BlastRadiusResult:
    source_relation: str
    source_column: str
    source_col_id: str
    found_in_graph: bool
    directly_affected_columns: tuple[str, ...]
    transitively_affected_columns: tuple[str, ...]
    affected_models: tuple[str, ...]
    dependency_paths: tuple[tuple[str, ...], ...]
    unresolved_limitations: tuple[str, ...]
    distinct_affected_model_count: int
    distinct_affected_column_count: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_relation": self.source_relation,
            "source_column": self.source_column,
            "source_col_id": self.source_col_id,
            "found_in_graph": self.found_in_graph,
            "directly_affected_columns": list(self.directly_affected_columns),
            "transitively_affected_columns": list(self.transitively_affected_columns),
            "affected_models": list(self.affected_models),
            "dependency_paths": [list(p) for p in self.dependency_paths],
            "unresolved_limitations": list(self.unresolved_limitations),
            "distinct_affected_model_count": self.distinct_affected_model_count,
            "distinct_affected_column_count": self.distinct_affected_column_count,
        }


@dataclass(frozen=True)
class LineageProjectGraph:
    project_name: str
    dialect: str
    sqlglot_version: str
    model_nodes: dict[str, ModelNode]
    column_nodes: dict[str, ColumnNode]
    model_edges: tuple[ModelEdge, ...]
    column_edges: tuple[ColumnEdge, ...]
    diagnostics: tuple[Diagnostic, ...] = field(default_factory=tuple)

    def summary(self) -> dict[str, Any]:
        models_only = [n for n in self.model_nodes.values() if n.node_type == "model"]
        parsed = sum(1 for n in models_only if n.parse_status == "PARSED")
        partial = sum(1 for n in models_only if n.parse_status == "PARTIAL")
        failed = sum(1 for n in models_only if n.parse_status == "FAILED")
        return {
            "project_name": self.project_name,
            "dialect": self.dialect,
            "sqlglot_version": self.sqlglot_version,
            "total_relations": len(self.model_nodes),
            "dbt_models_discovered": len(models_only),
            "models_parsed": parsed,
            "models_partial": partial,
            "models_failed": failed,
            "sources_discovered": sum(1 for n in self.model_nodes.values() if n.node_type == "source"),
            "seeds_discovered": sum(1 for n in self.model_nodes.values() if n.node_type == "seed"),
            "column_nodes": len(self.column_nodes),
            "model_edges": len(self.model_edges),
            "column_edges": len(self.column_edges),
            "diagnostics_count": len(self.diagnostics),
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "summary": self.summary(),
            "model_nodes": [self.model_nodes[k].to_dict() for k in sorted(self.model_nodes)],
            "column_nodes": [self.column_nodes[k].to_dict() for k in sorted(self.column_nodes)],
            "model_edges": [e.to_dict() for e in self.model_edges],
            "column_edges": [e.to_dict() for e in self.column_edges],
            "diagnostics": [d.to_dict() for d in self.diagnostics],
        }

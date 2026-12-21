"""Model- and column-level lineage graph builder with cycle-safe traversals."""

from __future__ import annotations

from collections import deque
from pathlib import Path

from analytics.lineage.column_lineage import extract_model_column_lineage
from analytics.lineage.dbt_resolver import load_dbt_project
from analytics.lineage.models import (
    ColumnEdge,
    ColumnNode,
    Diagnostic,
    EvidenceKind,
    LineageProjectGraph,
    ModelEdge,
    ModelNode,
)
from analytics.lineage.sql_parser import get_sqlglot_version, parse_sql_model


def _topo_sort_models(names: list[str], deps: dict[str, tuple[str, ...]]) -> list[str]:
    """Deterministic topological sort (falls back cleanly if cycles exist)."""
    name_set = set(names)
    indeg: dict[str, int] = {n: 0 for n in names}
    adj: dict[str, list[str]] = {n: [] for n in names}
    for n in sorted(names):
        for up in sorted(deps.get(n, ())):
            if up in name_set and up != n:
                adj[up].append(n)
                indeg[n] += 1

    queue = deque(sorted(n for n, deg in indeg.items() if deg == 0))
    order: list[str] = []
    while queue:
        cur = queue.popleft()
        order.append(cur)
        for nxt in adj[cur]:
            indeg[nxt] -= 1
            if indeg[nxt] == 0:
                queue.append(nxt)
    # Append any cyclic leftovers deterministically
    for n in sorted(names):
        if n not in order:
            order.append(n)
    return order


def build_project_lineage(
    dbt_project_dir: Path,
    *,
    dialect: str = "postgres",
) -> LineageProjectGraph:
    """Build deterministic model- and column-level lineage graphs from actual dbt SQL."""
    ctx = load_dbt_project(dbt_project_dir)

    model_nodes: dict[str, ModelNode] = {}
    column_nodes: dict[str, ColumnNode] = {}
    model_edges: list[ModelEdge] = []
    column_edges: list[ColumnEdge] = []
    diagnostics: list[Diagnostic] = []

    known_relations: dict[str, tuple[str, ...]] = {}
    relation_lookup: dict[str, str] = {}

    # 1. Register sources from YAML metadata
    for (sname, tname), smeta in sorted(ctx.sources.items()):
        nid = f"source:{smeta.qualified_name}"
        model_nodes[nid] = ModelNode(
            node_id=nid,
            name=smeta.qualified_name,
            node_type="source",
            layer=smeta.schema,
            path="models/sources.yml",
            materialization=None,
            parse_status="METADATA_ONLY",
            columns=smeta.columns,
        )
        known_relations[nid] = smeta.columns
        relation_lookup[smeta.qualified_name.lower()] = nid
        relation_lookup[tname.lower()] = nid
        for col in smeta.columns:
            cid = f"col:{nid}.{col}"
            column_nodes[cid] = ColumnNode(
                node_id=cid,
                relation_node_id=nid,
                relation_name=smeta.qualified_name,
                column_name=col,
                evidence_kind=EvidenceKind.DBT_METADATA,
            )

    # 2. Register seeds from CSV headers
    for seed_name, smeta in sorted(ctx.seeds.items()):
        nid = f"seed:{seed_name}"
        model_nodes[nid] = ModelNode(
            node_id=nid,
            name=seed_name,
            node_type="seed",
            layer="seed",
            path=str(smeta.path.name),
            materialization="seed",
            parse_status="METADATA_ONLY",
            columns=smeta.columns,
        )
        known_relations[nid] = smeta.columns
        relation_lookup[seed_name.lower()] = nid
        for col in smeta.columns:
            cid = f"col:{nid}.{col}"
            column_nodes[cid] = ColumnNode(
                node_id=cid,
                relation_node_id=nid,
                relation_name=seed_name,
                column_name=col,
                evidence_kind=EvidenceKind.DBT_METADATA,
            )

    # Register model names up front so forward/cyclic refs resolve cleanly
    for mname in sorted(ctx.models):
        relation_lookup[mname.lower()] = f"model:{mname}"

    # 3. Parse and extract lineage in topological dependency order
    order = _topo_sort_models(
        list(ctx.models.keys()),
        {m: mdl.refs for m, mdl in ctx.models.items()},
    )
    seen_model_edges: set[tuple[str, str, str]] = set()
    seen_col_edges: set[tuple[str, str, str]] = set()

    for mname in order:
        mdl = ctx.models[mname]
        mnid = f"model:{mname}"
        diagnostics.extend(mdl.diagnostics)

        # Record dbt-declared source and ref edges
        for sname, tname in mdl.sources:
            smeta = ctx.sources.get((sname, tname))
            snid = f"source:{smeta.qualified_name}" if smeta else f"source:{sname}.{tname}"
            key = (snid, mnid, "source")
            if key not in seen_model_edges:
                seen_model_edges.add(key)
                model_edges.append(
                    ModelEdge(
                        source_id=snid,
                        target_id=mnid,
                        relation_kind="source",
                        evidence_kind=EvidenceKind.DBT_METADATA if smeta else EvidenceKind.UNRESOLVED,
                    )
                )
        for ref_target in mdl.refs:
            rnid = f"seed:{ref_target}" if ref_target in ctx.seeds else f"model:{ref_target}"
            rkind = "seed" if ref_target in ctx.seeds else "ref"
            ekind = (
                EvidenceKind.DBT_METADATA
                if (ref_target in ctx.seeds or ref_target in ctx.models)
                else EvidenceKind.UNRESOLVED
            )
            key = (rnid, mnid, rkind)
            if key not in seen_model_edges:
                seen_model_edges.add(key)
                model_edges.append(ModelEdge(rnid, mnid, rkind, ekind))

        parsed = parse_sql_model(model_name=mname, sql=mdl.resolved_sql, dialect=dialect)
        diagnostics.extend(parsed.diagnostics)

        if parsed.ast is None:
            model_nodes[mnid] = ModelNode(
                node_id=mnid,
                name=mname,
                node_type="model",
                layer=mdl.layer,
                path=str(mdl.path.relative_to(ctx.project_dir)).replace("\\", "/"),
                materialization=mdl.materialization,
                parse_status="FAILED",
                columns=(),
            )
            continue

        ext = extract_model_column_lineage(
            model_name=mname,
            ast=parsed.ast,
            known_relations=known_relations,
            relation_lookup=relation_lookup,
        )
        diagnostics.extend(ext.diagnostics)
        known_relations[mnid] = ext.output_columns

        status = "PARTIAL" if (ext.partial or mdl.diagnostics) else "PARSED"
        model_nodes[mnid] = ModelNode(
            node_id=mnid,
            name=mname,
            node_type="model",
            layer=mdl.layer,
            path=str(mdl.path.relative_to(ctx.project_dir)).replace("\\", "/"),
            materialization=mdl.materialization,
            parse_status=status,
            columns=ext.output_columns,
        )

        for col in ext.output_columns:
            cid = f"col:{mnid}.{col}"
            column_nodes[cid] = ColumnNode(
                node_id=cid,
                relation_node_id=mnid,
                relation_name=mname,
                column_name=col,
                evidence_kind=EvidenceKind.PARTIALLY_RESOLVED if ext.partial else EvidenceKind.SQL_PARSED,
            )

        for dep in ext.dependencies:
            if not dep.source_relation or not dep.source_column:
                continue
            target_cid = f"col:{mnid}.{dep.output_column}"
            source_cid = f"col:{dep.source_relation}.{dep.source_column}"
            if source_cid not in column_nodes:
                column_nodes[source_cid] = ColumnNode(
                    node_id=source_cid,
                    relation_node_id=dep.source_relation,
                    relation_name=dep.source_relation.split(":", 1)[-1],
                    column_name=dep.source_column,
                    evidence_kind=dep.evidence_kind,
                )
            ekey = (source_cid, target_cid, mname)
            if ekey not in seen_col_edges:
                seen_col_edges.add(ekey)
                column_edges.append(
                    ColumnEdge(
                        source_col_id=source_cid,
                        target_col_id=target_cid,
                        model_name=mname,
                        mapping_type=dep.mapping_type,
                        evidence_kind=dep.evidence_kind,
                        expression_sql=dep.expression_sql,
                    )
                )

    return LineageProjectGraph(
        project_name=ctx.project_name,
        dialect=dialect,
        sqlglot_version=get_sqlglot_version(),
        model_nodes=model_nodes,
        column_nodes=column_nodes,
        model_edges=tuple(sorted(model_edges, key=lambda e: (e.source_id, e.target_id, e.relation_kind))),
        column_edges=tuple(sorted(column_edges, key=lambda e: (e.source_col_id, e.target_col_id, e.model_name))),
        diagnostics=tuple(diagnostics),
    )


def _bfs_traverse(start: str, adj: dict[str, list[str]]) -> list[str]:
    visited: set[str] = {start}
    queue: deque[str] = deque([start])
    result: list[str] = []
    while queue:
        cur = queue.popleft()
        for nxt in sorted(adj.get(cur, ())):
            if nxt not in visited:
                visited.add(nxt)
                result.append(nxt)
                queue.append(nxt)
    return sorted(result)


def get_upstream_models(graph: LineageProjectGraph, node_id: str) -> list[str]:
    rev: dict[str, list[str]] = {}
    for e in graph.model_edges:
        rev.setdefault(e.target_id, []).append(e.source_id)
    return _bfs_traverse(node_id, rev)


def get_downstream_models(graph: LineageProjectGraph, node_id: str) -> list[str]:
    fwd: dict[str, list[str]] = {}
    for e in graph.model_edges:
        fwd.setdefault(e.source_id, []).append(e.target_id)
    return _bfs_traverse(node_id, fwd)


def get_upstream_columns(graph: LineageProjectGraph, col_id: str) -> list[str]:
    rev: dict[str, list[str]] = {}
    for e in graph.column_edges:
        rev.setdefault(e.target_col_id, []).append(e.source_col_id)
    return _bfs_traverse(col_id, rev)


def get_downstream_columns(graph: LineageProjectGraph, col_id: str) -> list[str]:
    fwd: dict[str, list[str]] = {}
    for e in graph.column_edges:
        fwd.setdefault(e.source_col_id, []).append(e.target_col_id)
    return _bfs_traverse(col_id, fwd)

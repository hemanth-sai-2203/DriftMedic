"""Deterministic column-level blast-radius analysis."""

from __future__ import annotations

from collections import deque

from analytics.lineage.models import BlastRadiusResult, EvidenceKind, LineageProjectGraph


def resolve_column_node_id(
    graph: LineageProjectGraph,
    relation: str,
    column: str,
) -> str | None:
    """Resolve user-supplied relation + column name to canonical ColumnNode ID."""
    rel_l = relation.strip().lower()
    col_l = column.strip().lower()
    for cid, cnode in sorted(graph.column_nodes.items()):
        if (
            cnode.relation_node_id.lower() == rel_l
            or cnode.relation_name.lower() == rel_l
            or cnode.relation_node_id.split(":", 1)[-1].lower() == rel_l
        ) and cnode.column_name.lower() == col_l:
            return cid
    return None


def calculate_blast_radius(
    graph: LineageProjectGraph,
    *,
    relation: str,
    column: str,
    max_paths: int = 50,
    max_depth: int = 12,
) -> BlastRadiusResult:
    """Compute direct and transitive downstream impact for an upstream column."""
    source_cid = resolve_column_node_id(graph, relation, column)
    if source_cid is None:
        return BlastRadiusResult(
            source_relation=relation,
            source_column=column,
            source_col_id=f"col:{relation}.{column}",
            found_in_graph=False,
            directly_affected_columns=(),
            transitively_affected_columns=(),
            affected_models=(),
            dependency_paths=(),
            unresolved_limitations=(
                f"Column '{relation}.{column}' was not found in the extracted lineage graph.",
            ),
            distinct_affected_model_count=0,
            distinct_affected_column_count=0,
        )

    fwd: dict[str, list[str]] = {}
    edge_evidence: dict[tuple[str, str], EvidenceKind] = {}
    for e in graph.column_edges:
        fwd.setdefault(e.source_col_id, []).append(e.target_col_id)
        edge_evidence[(e.source_col_id, e.target_col_id)] = e.evidence_kind
    for k in fwd:
        fwd[k] = sorted(set(fwd[k]))

    direct: list[str] = list(fwd.get(source_cid, ()))
    direct_set = set(direct)

    # Cycle-safe BFS for transitive downstream columns & deterministic paths
    visited: set[str] = {source_cid, *direct_set}
    transitive: set[str] = set()
    paths: list[tuple[str, ...]] = []
    limitations: set[str] = set()

    queue: deque[tuple[str, ...]] = deque()
    for d in direct:
        p = (source_cid, d)
        queue.append(p)
        if len(paths) < max_paths:
            paths.append(p)
        ev = edge_evidence.get((source_cid, d))
        if ev in (EvidenceKind.PARTIALLY_RESOLVED, EvidenceKind.UNRESOLVED):
            limitations.add(f"Edge {source_cid} -> {d} is {ev.value}.")

    while queue:
        path = queue.popleft()
        cur = path[-1]
        if len(path) - 1 >= max_depth:
            limitations.add(f"Traversal truncated at max_depth={max_depth}.")
            continue
        for nxt in fwd.get(cur, ()):
            if nxt in path:
                limitations.add(f"Cycle detected and skipped at '{nxt}'.")
                continue
            new_path = (*path, nxt)
            ev = edge_evidence.get((cur, nxt))
            if ev in (EvidenceKind.PARTIALLY_RESOLVED, EvidenceKind.UNRESOLVED):
                limitations.add(f"Edge {cur} -> {nxt} is {ev.value}.")
            if nxt not in visited:
                visited.add(nxt)
                if nxt not in direct_set:
                    transitive.add(nxt)
                queue.append(new_path)
            if len(paths) < max_paths and new_path not in paths:
                paths.append(new_path)

    all_affected_cols = sorted(direct_set | transitive)
    affected_models = sorted(
        {
            graph.column_nodes[cid].relation_node_id
            for cid in all_affected_cols
            if cid in graph.column_nodes
        }
    )

    return BlastRadiusResult(
        source_relation=relation,
        source_column=column,
        source_col_id=source_cid,
        found_in_graph=True,
        directly_affected_columns=tuple(sorted(direct_set)),
        transitively_affected_columns=tuple(sorted(transitive)),
        affected_models=tuple(affected_models),
        dependency_paths=tuple(sorted(paths)),
        unresolved_limitations=tuple(sorted(limitations)),
        distinct_affected_model_count=len(affected_models),
        distinct_affected_column_count=len(all_affected_cols),
    )

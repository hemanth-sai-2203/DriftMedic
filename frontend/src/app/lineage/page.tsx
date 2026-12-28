"use client";

import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";
import { Background, Controls, ReactFlow, type Edge, type Node } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import {
  driftmedicApi,
  type BlastRadiusResponse,
  type LineageGraphResponse,
} from "@/lib/api";

const LAYER_COLUMN: Record<string, number> = {
  raw: 0,
  seed: 0,
  staging: 1,
  intermediate: 2,
  marts: 3,
};

function LineageContent() {
  const searchParams = useSearchParams();
  const relParam = searchParams.get("relation")?.trim() ?? "";
  const colParam = searchParams.get("column")?.trim() ?? "";

  const [graph, setGraph] = useState<LineageGraphResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);
  const [blastRel, setBlastRel] = useState(relParam || "raw.online_retail_ii");
  const [blastCol, setBlastCol] = useState(colParam || "price");
  const [blastResult, setBlastResult] = useState<BlastRadiusResponse | null>(null);
  const [blastError, setBlastError] = useState<string | null>(null);
  const [blastLoading, setBlastLoading] = useState(false);
  const [deepLinkNotice, setDeepLinkNotice] = useState<string | null>(null);

  const deepLinkRanRef = useRef<string>("");

  const runBlastRadius = useCallback(async (relation: string, column: string) => {
    if (!relation.trim() || !column.trim()) return;
    setBlastLoading(true);
    setBlastError(null);
    try {
      const res = await driftmedicApi.getBlastRadius(relation.trim(), column.trim());
      setBlastResult(res);
    } catch (err) {
      setBlastError(err instanceof Error ? err.message : "Blast-radius lookup failed");
    } finally {
      setBlastLoading(false);
    }
  }, []);

  const loadGraph = useCallback(() => {
    setLoading(true);
    setError(null);
    driftmedicApi
      .getLineageGraph()
      .then(setGraph)
      .catch((err) => setError(err instanceof Error ? err.message : "Failed to load lineage graph"))
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => {
    loadGraph();
  }, [loadGraph]);

  useEffect(() => {
    if (!graph || !relParam) return;
    const key = `${relParam}::${colParam}`;
    if (deepLinkRanRef.current === key) return;
    deepLinkRanRef.current = key;

    const normalized = relParam.toLowerCase();
    const matched = graph.nodes.find(
      (n) =>
        n.name.toLowerCase() === normalized ||
        n.id.toLowerCase() === normalized ||
        n.name.toLowerCase().endsWith(`.${normalized}`),
    );
    setBlastRel(relParam);
    if (colParam) setBlastCol(colParam);

    if (matched) {
      setSelectedNodeId(matched.id);
      setDeepLinkNotice(null);
    } else {
      setSelectedNodeId(null);
      setDeepLinkNotice(`No graph node matched relation "${relParam}". Verify the relation name or inspect nodes below.`);
    }

    if (colParam) {
      void runBlastRadius(relParam, colParam);
    }
  }, [graph, relParam, colParam, runBlastRadius]);

  const handleBlastRadius = async (e: React.FormEvent) => {
    e.preventDefault();
    await runBlastRadius(blastRel, blastCol);
  };

  const impactedModelSet = useMemo(
    () => new Set(blastResult?.affected_models ?? []),
    [blastResult],
  );

  const { nodes, edges } = useMemo(() => {
    if (!graph) return { nodes: [] as Node[], edges: [] as Edge[] };
    const q = search.trim().toLowerCase();
    const visibleNodes = q
      ? graph.nodes.filter(
          (n) => n.name.toLowerCase().includes(q) || (n.layer ?? "").toLowerCase().includes(q),
        )
      : graph.nodes;
    const visibleIds = new Set(visibleNodes.map((n) => n.id));
    const layerOffsets: Record<number, number> = {};

    const rfNodes: Node[] = visibleNodes.map((n) => {
      const col = LAYER_COLUMN[(n.layer ?? n.schema ?? "").toLowerCase()] ?? 2;
      const row = layerOffsets[col] ?? 0;
      layerOffsets[col] = row + 1;
      const isSource = n.node_type === "source";
      const isSeed = n.node_type === "seed";
      const isImpacted = impactedModelSet.has(n.id);
      const isSelected = selectedNodeId === n.id;
      const borderColor = isSelected
        ? "#38bdf8"
        : isImpacted
          ? "#ef4444"
          : isSource
            ? "#f59e0b"
            : isSeed
              ? "#64748b"
              : "#10b981";
      return {
        id: n.id,
        position: { x: col * 300, y: row * 84 },
        data: { label: `${n.name} (${n.column_count} cols)` },
        style: {
          background: isImpacted ? "#3f151b" : isSelected ? "#0c2536" : "#111827",
          color: "#e2e8f0",
          border: `2px solid ${borderColor}`,
          borderRadius: 6,
          fontSize: 12,
          padding: 8,
          width: 240,
        },
      };
    });

    const rfEdges: Edge[] = graph.edges
      .filter((e) => visibleIds.has(e.source) && visibleIds.has(e.target))
      .map((e) => ({
        id: e.id,
        source: e.source,
        target: e.target,
        animated: impactedModelSet.has(e.target),
        style: { stroke: impactedModelSet.has(e.target) ? "#ef4444" : "#64748b" },
      }));

    return { nodes: rfNodes, edges: rfEdges };
  }, [graph, search, impactedModelSet, selectedNodeId]);

  const selectedNode = useMemo(
    () => graph?.nodes.find((n) => n.id === selectedNodeId) ?? null,
    [graph, selectedNodeId],
  );

  return (
    <div className="space-y-4 max-w-7xl">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold text-slate-100">Lineage Graph</h1>
          <p className="text-sm text-slate-400">
            Interactive React Flow view of the Phase 13 SQLGlot dbt dependency graph.
            {graph && ` (${graph.nodes.length} relations, ${graph.edges.length} edges, ${graph.column_node_count} columns)`}
          </p>
        </div>
        <input
          type="search"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Filter relations or layer..."
          className="bg-[#0d1322] border border-slate-700 rounded-md px-3 py-1.5 text-sm placeholder:text-slate-500"
        />
      </div>

      {loading && !graph && (
        <div className="text-sm text-slate-400">Loading dbt lineage graph from backend...</div>
      )}

      {error && (
        <div className="p-3 rounded-md border border-amber-800 bg-amber-950/40 text-amber-200 text-sm flex flex-wrap items-center justify-between gap-2">
          <span>{error}</span>
          <button
            type="button"
            onClick={loadGraph}
            className="px-3 py-1 rounded border border-amber-700 hover:bg-amber-900/40 text-xs font-medium"
          >
            Retry
          </button>
        </div>
      )}

      {deepLinkNotice && (
        <div className="p-3 rounded-md border border-amber-800/70 bg-amber-950/30 text-amber-200 text-xs">
          {deepLinkNotice}
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-4 gap-4">
        <div className="lg:col-span-3 h-[560px] rounded-lg border border-slate-800 bg-[#0d1322] overflow-hidden">
          <ReactFlow
            nodes={nodes}
            edges={edges}
            fitView
            onNodeClick={(_evt, node) => {
              setSelectedNodeId(node.id);
              const meta = graph?.nodes.find((n) => n.id === node.id);
              if (meta) setBlastRel(meta.name);
            }}
          >
            <Background color="#1e293b" gap={18} />
            <Controls />
          </ReactFlow>
        </div>

        <aside className="space-y-4">
          <div className="p-3.5 rounded-lg border border-slate-800 bg-[#0d1322] text-xs space-y-1.5">
            <div className="font-medium text-slate-200">Selected Node</div>
            {selectedNode ? (
              <>
                <div className="font-mono text-emerald-300 break-all">{selectedNode.name}</div>
                <div className="text-slate-400">Type: {selectedNode.node_type}</div>
                <div className="text-slate-400">Layer: {selectedNode.layer ?? selectedNode.schema}</div>
                <div className="text-slate-400">Columns: {selectedNode.column_count}</div>
              </>
            ) : (
              <div className="text-slate-500">Click any node in the graph to inspect it.</div>
            )}
          </div>

          <form onSubmit={handleBlastRadius} className="p-3.5 rounded-lg border border-slate-800 bg-[#0d1322] text-xs space-y-2">
            <div className="font-medium text-slate-200">Column Blast Radius</div>
            <input
              value={blastRel}
              onChange={(e) => setBlastRel(e.target.value)}
              placeholder="relation (e.g. raw.online_retail_ii)"
              aria-label="Relation name"
              className="w-full bg-slate-900 border border-slate-700 rounded px-2 py-1"
            />
            <input
              value={blastCol}
              onChange={(e) => setBlastCol(e.target.value)}
              placeholder="column (e.g. price)"
              aria-label="Column name"
              className="w-full bg-slate-900 border border-slate-700 rounded px-2 py-1"
            />
            <button
              type="submit"
              disabled={blastLoading}
              className="w-full px-3 py-1.5 rounded bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white font-medium"
            >
              {blastLoading ? "Computing..." : "Highlight Impact"}
            </button>
            {blastError && <div className="text-red-300">{blastError}</div>}
            {blastResult && (
              <div className="pt-1 space-y-1.5 text-slate-300">
                <div>
                  Found: <strong>{blastResult.found_in_graph ? "yes" : "no"}</strong>
                </div>
                <div>Impacted models: <strong>{blastResult.distinct_affected_model_count}</strong></div>
                <div>Impacted columns: <strong>{blastResult.distinct_affected_column_count}</strong></div>
                {blastResult.affected_models.length > 0 && (
                  <div className="pt-1 space-y-1">
                    <div className="text-[11px] text-slate-400">Affected models:</div>
                    <ul className="space-y-0.5 font-mono text-[10px] text-red-300 break-all">
                      {blastResult.affected_models.map((m) => (
                        <li key={m}>{m}</li>
                      ))}
                    </ul>
                  </div>
                )}
              </div>
            )}
          </form>
        </aside>
      </div>
    </div>
  );
}

export default function LineagePage() {
  return (
    <Suspense fallback={<div className="text-sm text-slate-400">Loading lineage graph...</div>}>
      <LineageContent />
    </Suspense>
  );
}

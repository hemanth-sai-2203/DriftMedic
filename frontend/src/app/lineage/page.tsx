"use client";

import { useEffect, useMemo, useState } from "react";
import { Background, Controls, ReactFlow, type Edge, type Node } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { driftmedicApi, type LineageGraphResponse } from "@/lib/api";

export default function LineagePage() {
  const [graph, setGraph] = useState<LineageGraphResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    driftmedicApi
      .getLineageGraph()
      .then(setGraph)
      .catch((err) => setError(err instanceof Error ? err.message : "Failed to load lineage graph"));
  }, []);

  const { nodes, edges } = useMemo(() => {
    if (!graph) return { nodes: [] as Node[], edges: [] as Edge[] };
    const colWidth = 260;
    const rowHeight = 90;
    const rfNodes: Node[] = graph.nodes.map((n, idx) => ({
      id: n.id,
      position: { x: (idx % 4) * colWidth, y: Math.floor(idx / 4) * rowHeight },
      data: { label: `${n.name} (${n.column_count} cols)` },
      style: {
        background: "#111827",
        color: "#e2e8f0",
        border: n.node_type.toLowerCase().includes("source") ? "1px solid #f59e0b" : "1px solid #10b981",
        borderRadius: 6,
        fontSize: 12,
        padding: 8,
      },
    }));
    const rfEdges: Edge[] = graph.edges.map((e) => ({
      id: e.id,
      source: e.source,
      target: e.target,
      animated: true,
      style: { stroke: "#64748b" },
    }));
    return { nodes: rfNodes, edges: rfEdges };
  }, [graph]);

  return (
    <div className="space-y-4 h-[calc(100vh-5rem)] flex flex-col">
      <div>
        <h1 className="text-2xl font-semibold text-slate-100">Lineage Graph</h1>
        <p className="text-sm text-slate-400">
          Interactive React Flow visualization of the Phase 13 SQLGlot dbt dependency graph.
          {graph && ` (${graph.nodes.length} relations, ${graph.edges.length} edges, ${graph.column_node_count} columns)`}
        </p>
      </div>
      {error && (
        <div className="p-3 rounded-md border border-amber-800 bg-amber-950/40 text-amber-200 text-sm">
          {error}
        </div>
      )}
      <div className="flex-1 rounded-lg border border-slate-800 bg-[#0d1322] overflow-hidden">
        <ReactFlow nodes={nodes} edges={edges} fitView>
          <Background color="#1e293b" gap={18} />
          <Controls />
        </ReactFlow>
      </div>
    </div>
  );
}

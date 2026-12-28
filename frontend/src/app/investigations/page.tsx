import Link from "next/link";

const MCP_TOOLS = [
  "get_incident(incident_id)",
  "list_incident_evidence(incident_id)",
  "list_incident_analyses(incident_id)",
  "get_analysis_report(incident_id, analysis_id)",
  "build_dbt_lineage_summary()",
  "calculate_column_blast_radius(relation_name, column_name)",
  "run_deterministic_rca(incident_id, include_dbt_lineage=True, actor='mcp_client')",
];

const LANGGRAPH_NODES = [
  "load_incident",
  "assess_evidence",
  "gather_lineage",
  "run_rca",
  "generate_narrative",
  "validate_narrative",
  "finalize",
];

export default function InvestigationsPage() {
  return (
    <div className="space-y-6 max-w-5xl">
      <div>
        <h1 className="text-2xl font-semibold text-slate-100">Agentic Investigations (Phase 16)</h1>
        <p className="text-sm text-slate-400">
          Bounded LangGraph workflow backed by authoritative Phase 14 deterministic RCA. Gemini is
          strictly limited to evidence-grounded narrative synthesis.
        </p>
      </div>

      <div className="p-4 rounded-lg border border-sky-800/60 bg-sky-950/25 text-xs text-sky-200 space-y-1">
        <div className="font-medium">No Global Investigation Feed Endpoint</div>
        <p className="text-sky-200/80">
          The backend exposes investigations per incident via{" "}
          <code className="font-mono">GET /api/v1/incidents/&lt;id&gt;/investigations</code>. Select an
          incident below to inspect its recorded investigations, tool calls, and citation checks.
        </p>
        <div className="pt-1.5">
          <Link
            href="/incidents"
            className="inline-block px-3 py-1.5 rounded bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-medium"
          >
            Browse Incidents
          </Link>
        </div>
      </div>

      <section className="p-4 rounded-lg border border-slate-800 bg-[#0d1322] space-y-3">
        <h2 className="text-base font-medium text-slate-100">LangGraph Execution Flow</h2>
        <div className="flex flex-wrap items-center gap-1.5 text-xs font-mono">
          {LANGGRAPH_NODES.map((node, idx) => (
            <span key={node} className="inline-flex items-center gap-1.5">
              <span className="px-2 py-1 rounded bg-slate-900 border border-slate-700 text-slate-200">
                {node}
              </span>
              {idx < LANGGRAPH_NODES.length - 1 && <span className="text-slate-500">→</span>}
            </span>
          ))}
        </div>
        <p className="text-xs text-slate-400">
          Bounded by <code className="font-mono">INVESTIGATION_MAX_ITERATIONS</code>,{" "}
          <code className="font-mono">INVESTIGATION_MAX_TOOL_CALLS</code>, and{" "}
          <code className="font-mono">INVESTIGATION_MAX_DURATION_SECONDS</code>. Offline tests use{" "}
          <code className="font-mono">MemorySaver</code>; production persistence uses{" "}
          <code className="font-mono">PostgresSaver</code>.
        </p>
      </section>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
        <section className="p-4 rounded-lg border border-slate-800 bg-[#0d1322] space-y-2.5">
          <h2 className="text-sm font-medium text-slate-100">7 Allowlisted Tools (InvestigationToolkit &amp; MCP)</h2>
          <ul className="space-y-1 font-mono text-[11px] text-emerald-300">
            {MCP_TOOLS.map((t) => (
              <li key={t} className="break-all">
                {t}
              </li>
            ))}
          </ul>
        </section>

        <section className="p-4 rounded-lg border border-slate-800 bg-[#0d1322] space-y-2.5">
          <h2 className="text-sm font-medium text-slate-100">Architecture &amp; Safety Boundaries</h2>
          <ul className="list-disc pl-4 text-slate-300 space-y-1.5 leading-relaxed">
            <li>
              <strong>In-process vs. MCP Server:</strong> The LangGraph workflow calls{" "}
              <code className="font-mono">InvestigationToolkit</code> directly in-process;{" "}
              <code className="font-mono">analytics/investigation/mcp_server.py</code> exposes the same
              7 tools independently over Streamable HTTP.
            </li>
            <li>
              <strong>Gemini Narrative Role:</strong> Only formats explanations from actual evidence.
              Cannot modify deterministic RCA scores, invent evidence, generate SQL patches, or execute SQL/dbt.
            </li>
            <li>
              <strong>Citation Validation:</strong> Unsupported evidence IDs are automatically stripped
              and logged in <code className="font-mono">invalid_citations</code>.
            </li>
            <li>
              <strong>No Auto-Resolution:</strong> An investigation never marks an incident{" "}
              <code className="font-mono">RESOLVED</code>.
            </li>
          </ul>
        </section>
      </div>
    </div>
  );
}

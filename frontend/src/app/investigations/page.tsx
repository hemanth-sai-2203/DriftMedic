import Link from "next/link";

export default function InvestigationsPage() {
  return (
    <div className="space-y-4 max-w-4xl">
      <h1 className="text-2xl font-semibold text-slate-100">Agentic Investigations</h1>
      <p className="text-sm text-slate-400">
        Bounded Phase 16 LangGraph investigations run via the authenticated FastAPI backend.
        Phase 14 deterministic RCA always remains authoritative for root-cause ranking.
      </p>
      <div className="p-5 rounded-lg border border-slate-800 bg-[#0d1322] space-y-3 text-sm text-slate-300">
        <p>Select an incident to launch a new investigation or inspect cited evidence and tool execution history.</p>
        <Link
          href="/incidents"
          className="inline-block px-3.5 py-2 rounded-md bg-emerald-600 hover:bg-emerald-500 text-white text-sm font-medium"
        >
          Browse Incidents
        </Link>
      </div>
    </div>
  );
}

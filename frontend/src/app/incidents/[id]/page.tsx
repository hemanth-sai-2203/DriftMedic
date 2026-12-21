"use client";

import { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import {
  driftmedicApi,
  type AnalysisRecord,
  type EvidenceItem,
  type Incident,
  type InvestigationRecord,
} from "@/lib/api";

export default function IncidentDetailPage() {
  const params = useParams<{ id: string }>();
  const id = params.id;

  const [incident, setIncident] = useState<Incident | null>(null);
  const [evidence, setEvidence] = useState<EvidenceItem[]>([]);
  const [analyses, setAnalyses] = useState<AnalysisRecord[]>([]);
  const [investigations, setInvestigations] = useState<InvestigationRecord[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [launching, setLaunching] = useState(false);

  const loadAll = async () => {
    try {
      const [inc, ev, an, inv] = await Promise.all([
        driftmedicApi.getIncident(id),
        driftmedicApi.listEvidence(id),
        driftmedicApi.listAnalyses(id),
        driftmedicApi.listInvestigations(id),
      ]);
      setIncident(inc);
      setEvidence(ev);
      setAnalyses(an);
      setInvestigations(inv);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load incident details");
    }
  };

  useEffect(() => {
    if (id) loadAll();
  }, [id]);

  const handleLaunchInvestigation = async () => {
    setLaunching(true);
    try {
      await driftmedicApi.launchInvestigation(id, true);
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to launch investigation");
    } finally {
      setLaunching(false);
    }
  };

  if (error) {
    return <div className="p-4 rounded-lg border border-red-800 bg-red-950/40 text-red-200 text-sm">{error}</div>;
  }
  if (!incident) {
    return <div className="text-sm text-slate-400">Loading incident...</div>;
  }

  return (
    <div className="space-y-6 max-w-6xl">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold text-slate-100">{incident.title}</h1>
          <p className="text-sm text-slate-400 mt-1">{incident.description || "No description provided."}</p>
          <div className="flex gap-2 mt-3 text-xs">
            <span className="px-2 py-0.5 rounded bg-slate-800 text-slate-200">Status: {incident.status}</span>
            <span className="px-2 py-0.5 rounded bg-slate-800 text-amber-300">Severity: {incident.severity}</span>
            <span className="px-2 py-0.5 rounded bg-slate-800 text-slate-300">Pipeline: {incident.source_pipeline}</span>
          </div>
        </div>
        <button
          onClick={handleLaunchInvestigation}
          disabled={launching}
          className="px-4 py-2 rounded-md bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white text-sm font-medium"
        >
          {launching ? "Running Investigation..." : "Run Investigation"}
        </button>
      </div>

      <section className="p-4 rounded-lg border border-slate-800 bg-[#0d1322] space-y-3">
        <h2 className="text-base font-medium text-slate-100">Evidence ({evidence.length})</h2>
        {evidence.length === 0 ? (
          <div className="text-sm text-slate-400">No evidence items attached yet.</div>
        ) : (
          <div className="space-y-2">
            {evidence.map((ev) => (
              <div key={ev.id} className="p-3 rounded border border-slate-800 bg-slate-900/50 text-xs">
                <div className="flex justify-between">
                  <span className="font-mono text-emerald-300">{ev.reference_id}</span>
                  <span className="text-slate-400">{ev.evidence_source}</span>
                </div>
                {ev.relation_name && (
                  <div className="text-slate-400 mt-1">
                    {ev.relation_name}{ev.column_name ? `.${ev.column_name}` : ""}
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </section>

      <section className="p-4 rounded-lg border border-slate-800 bg-[#0d1322] space-y-3">
        <h2 className="text-base font-medium text-slate-100">
          Authoritative Deterministic RCA — Phase 14 ({analyses.length})
        </h2>
        {analyses.length === 0 ? (
          <div className="text-sm text-slate-400">No RCA analysis persisted yet.</div>
        ) : (
          analyses.map((a) => (
            <div key={a.id} className="p-3 rounded border border-slate-800 bg-slate-900/50 text-xs space-y-1">
              <div className="font-medium text-slate-200">
                Version {a.version} — {a.analysis_status} (confidence: {a.confidence_category})
              </div>
              <div className="text-slate-400">
                Leading candidate: <span className="font-mono text-slate-200">{a.leading_candidate_id ?? "none"}</span>
              </div>
              <div className="text-slate-400">Source vs Transformation: {a.source_vs_transformation}</div>
            </div>
          ))
        )}
      </section>

      <section className="p-4 rounded-lg border border-slate-800 bg-[#0d1322] space-y-3">
        <h2 className="text-base font-medium text-slate-100">
          Agentic Investigations — Phase 16 ({investigations.length})
        </h2>
        {investigations.length === 0 ? (
          <div className="text-sm text-slate-400">No agentic investigations recorded yet.</div>
        ) : (
          investigations.map((inv) => (
            <div key={inv.id} className="p-3 rounded border border-slate-800 bg-slate-900/50 text-xs space-y-1.5">
              <div className="flex justify-between">
                <span className="font-medium text-sky-300">{inv.status}</span>
                <span className="text-slate-400">checkpoint: {inv.checkpoint_backend}</span>
              </div>
              <div className="text-slate-200">{inv.narrative || "No narrative generated."}</div>
              <div className="text-slate-400">
                Cited evidence: {inv.cited_evidence_ids.length ? inv.cited_evidence_ids.join(", ") : "none"}
              </div>
            </div>
          ))
        )}
      </section>
    </div>
  );
}

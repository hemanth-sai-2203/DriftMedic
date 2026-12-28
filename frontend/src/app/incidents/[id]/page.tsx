"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import {
  ApiError,
  driftmedicApi,
  type AnalysisRecord,
  type EventRecord,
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
  const [events, setEvents] = useState<EventRecord[]>([]);
  const [publicDemoMode, setPublicDemoMode] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [launching, setLaunching] = useState(false);

  const loadAll = useCallback(async () => {
    try {
      const [inc, ev, an, inv, evt, summary] = await Promise.all([
        driftmedicApi.getIncident(id),
        driftmedicApi.listEvidence(id),
        driftmedicApi.listAnalyses(id),
        driftmedicApi.listInvestigations(id),
        driftmedicApi.listEvents(id),
        driftmedicApi.getDashboardSummary().catch(() => null),
      ]);
      setIncident(inc);
      setEvidence(ev);
      setAnalyses(an);
      setInvestigations(inv);
      setEvents(evt);
      setPublicDemoMode(Boolean(summary?.public_demo_mode));
      setError(null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) {
        setError(`Incident "${id}" was not found. It may have been removed or the ID is invalid.`);
      } else {
        setError(err instanceof Error ? err.message : "Failed to load incident details");
      }
    }
  }, [id]);

  useEffect(() => {
    if (id) loadAll();
  }, [id, loadAll]);

  const handleLaunchInvestigation = async () => {
    setLaunching(true);
    setActionError(null);
    try {
      await driftmedicApi.launchInvestigation(id, true);
      await loadAll();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Failed to launch investigation");
    } finally {
      setLaunching(false);
    }
  };

  if (error) {
    return (
      <div className="space-y-4 max-w-3xl">
        <Link href="/incidents" className="text-xs text-slate-400 hover:text-slate-200">
          ← Back to Incidents
        </Link>
        <div className="p-4 rounded-lg border border-red-800 bg-red-950/40 text-red-200 text-sm space-y-2">
          <div>{error}</div>
          <button
            type="button"
            onClick={() => void loadAll()}
            className="px-3 py-1 rounded border border-red-700 hover:bg-red-900/40 text-xs"
          >
            Retry
          </button>
        </div>
      </div>
    );
  }
  if (!incident) {
    return <div className="text-sm text-slate-400">Loading incident...</div>;
  }

  return (
    <div className="space-y-6 max-w-6xl">
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-400">
        <Link href="/incidents" className="hover:text-slate-200">
          ← Back to Incidents
        </Link>
        <div className="flex gap-3">
          <Link href="/lineage" className="hover:text-emerald-300">
            SQL Lineage →
          </Link>
          <Link href="/remediation" className="hover:text-emerald-300">
            Remediation Validator →
          </Link>
        </div>
      </div>
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold text-slate-100">{incident.title}</h1>
          <p className="text-sm text-slate-400 mt-1">{incident.description || "No description provided."}</p>
          <div className="flex flex-wrap gap-2 mt-3 text-xs">
            <span className="px-2 py-0.5 rounded bg-slate-800 text-slate-200">Status: {incident.status}</span>
            <span className="px-2 py-0.5 rounded bg-slate-800 text-amber-300">Severity: {incident.severity}</span>
            <span className="px-2 py-0.5 rounded bg-slate-800 text-slate-300">Pipeline: {incident.source_pipeline}</span>
            <span className="px-2 py-0.5 rounded bg-slate-800 text-slate-300">Priority: P{incident.priority}</span>
          </div>
        </div>
        <div className="text-right space-y-1">
          <button
            type="button"
            onClick={handleLaunchInvestigation}
            disabled={launching || publicDemoMode}
            title={publicDemoMode ? "Disabled in read-only public demo mode" : "Run bounded Phase 16 investigation"}
            className="px-4 py-2 rounded-md bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 disabled:cursor-not-allowed text-white text-sm font-medium"
          >
            {launching ? "Running Investigation..." : "Run Investigation"}
          </button>
          {publicDemoMode && (
            <div className="text-[11px] text-amber-300">Read-only demo mode (enforced server-side)</div>
          )}
        </div>
      </div>

      {actionError && (
        <div className="p-3 rounded-lg border border-red-800 bg-red-950/40 text-red-200 text-xs">
          {actionError}
        </div>
      )}

      <section className="p-4 rounded-lg border border-slate-800 bg-[#0d1322] space-y-3">
        <h2 className="text-base font-medium text-slate-100">Evidence ({evidence.length})</h2>
        {evidence.length === 0 ? (
          <div className="text-sm text-slate-400">No evidence items attached yet.</div>
        ) : (
          <div className="space-y-2">
            {evidence.map((ev) => {
              const p = ev.payload;
              const expl = String(p.explanation ?? p.message ?? "");
              return (
                <div key={ev.id} className="p-3 rounded border border-slate-800 bg-slate-900/50 text-xs space-y-1">
                  <div className="flex flex-wrap justify-between gap-2">
                    <span className="font-mono text-emerald-300">{ev.reference_id}</span>
                    <span className="text-slate-400">
                      {ev.evidence_source} · {String(p.status ?? ev.evidence_type)}
                    </span>
                  </div>
                  {(ev.relation_name || ev.column_name) && (
                    <div className="flex flex-wrap items-center justify-between gap-2 text-slate-400">
                      <span>
                        Scope: <span className="font-mono text-slate-300">{ev.relation_name ?? "—"}{ev.column_name ? `.${ev.column_name}` : ""}</span>
                      </span>
                      {ev.relation_name && (
                        <Link
                          href={`/lineage?relation=${encodeURIComponent(ev.relation_name)}${ev.column_name ? `&column=${encodeURIComponent(ev.column_name)}` : ""}`}
                          className="text-emerald-300 hover:underline"
                        >
                          Inspect in Lineage →
                        </Link>
                      )}
                    </div>
                  )}
                  {(p.observed_value !== undefined || p.expected_value !== undefined) && (
                    <div className="text-slate-300">
                      Observed: <span className="font-mono">{JSON.stringify(p.observed_value)}</span> · Expected:{" "}
                      <span className="font-mono">{JSON.stringify(p.expected_value)}</span>
                    </div>
                  )}
                  {expl && <div className="text-slate-300">{expl}</div>}
                </div>
              );
            })}
          </div>
        )}
      </section>

      <section className="p-4 rounded-lg border border-slate-800 bg-[#0d1322] space-y-3">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 className="text-base font-medium text-slate-100">
            Authoritative Deterministic RCA — Phase 14 ({analyses.length})
          </h2>
          <span className="text-[11px] text-slate-500">Heuristic ranking scores — not calibrated probabilities</span>
        </div>
        {analyses.length === 0 ? (
          <div className="text-sm text-slate-400">No RCA analysis persisted yet.</div>
        ) : (
          analyses.map((a) => {
            const cands = a.report_json?.ranked_candidates ?? [];
            const affectedModels = a.report_json?.affected_models ?? [];
            const notes = a.report_json?.diagnostics_and_limitations ?? [];
            return (
              <div key={a.id} className="p-3 rounded border border-slate-800 bg-slate-900/50 text-xs space-y-2">
                <div className="flex flex-wrap justify-between gap-2 font-medium text-slate-200">
                  <span>
                    Version {a.version} — {a.analysis_status} (confidence: {a.confidence_category})
                  </span>
                  <span className="text-slate-400">Origin: {a.source_vs_transformation}</span>
                </div>
                {a.report_json?.summary && <div className="text-slate-300">{a.report_json.summary}</div>}
                {cands.length > 0 && (
                  <div className="space-y-1.5 pt-1">
                    {cands.map((c) => (
                      <div key={c.candidate_id} className="p-2 rounded bg-slate-950/60 border border-slate-800 space-y-0.5">
                        <div className="flex flex-wrap justify-between gap-2">
                          <span className="font-mono text-emerald-300">{c.candidate_id}</span>
                          <span className="text-slate-300">heuristic score={c.score} · {c.confidence}</span>
                        </div>
                        <div className="text-slate-400">{c.lineage_summary}</div>
                      </div>
                    ))}
                  </div>
                )}
                {affectedModels.length > 0 && (
                  <div className="text-slate-400">
                    Affected models: <span className="font-mono text-slate-300">{affectedModels.join(", ")}</span>
                  </div>
                )}
                {notes.length > 0 && (
                  <ul className="list-disc pl-4 text-slate-400 space-y-0.5">
                    {notes.map((n, idx) => (
                      <li key={idx}>{n}</li>
                    ))}
                  </ul>
                )}
              </div>
            );
          })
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
              <div className="flex flex-wrap justify-between gap-2">
                <span className="font-medium text-sky-300">{inv.status}</span>
                <span className="text-slate-400">
                  iterations: {inv.iteration_count} · checkpoint: {inv.checkpoint_backend}
                </span>
              </div>
              <div className="text-slate-200">{inv.narrative || "No narrative generated."}</div>
              <div className="text-slate-400">
                Cited evidence: {inv.cited_evidence_ids.length ? inv.cited_evidence_ids.join(", ") : "none"}
              </div>
              {inv.invalid_citations.length > 0 && (
                <div className="text-amber-300">
                  Stripped unsupported citations: {inv.invalid_citations.join(", ")}
                </div>
              )}
              {inv.unresolved_questions.length > 0 && (
                <ul className="list-disc pl-4 text-slate-400">
                  {inv.unresolved_questions.map((q, idx) => (
                    <li key={idx}>{q}</li>
                  ))}
                </ul>
              )}
              {inv.error_message && <div className="text-red-300">Error: {inv.error_message}</div>}
              {inv.tool_calls.length > 0 && (
                <div className="pt-1 text-slate-400">
                  Tools: {inv.tool_calls.map((t) => `${t.tool_name} (${t.status})`).join(" → ")}
                </div>
              )}
            </div>
          ))
        )}
      </section>

      <section className="p-4 rounded-lg border border-slate-800 bg-[#0d1322] space-y-3">
        <h2 className="text-base font-medium text-slate-100">Lifecycle Timeline ({events.length})</h2>
        {events.length === 0 ? (
          <div className="text-sm text-slate-400">No lifecycle events recorded.</div>
        ) : (
          <ol className="space-y-1.5 text-xs">
            {events.map((ev) => (
              <li key={ev.id} className="flex flex-wrap justify-between gap-2 border-b border-slate-800/70 pb-1.5">
                <span>
                  <span className="font-mono text-slate-200">{ev.event_type}</span>
                  {ev.new_status && <span className="text-slate-400"> → {ev.new_status}</span>}
                  <span className="text-slate-500"> · by {ev.actor}</span>
                </span>
                <span className="text-slate-500">{new Date(ev.recorded_at).toLocaleString()}</span>
              </li>
            ))}
          </ol>
        )}
      </section>
    </div>
  );
}

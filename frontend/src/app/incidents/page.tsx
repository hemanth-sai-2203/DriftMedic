"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { driftmedicApi, type Incident } from "@/lib/api";

export default function IncidentsPage() {
  const [items, setItems] = useState<Incident[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [statusFilter, setStatusFilter] = useState("");
  const [severityFilter, setSeverityFilter] = useState("");

  useEffect(() => {
    setLoading(true);
    driftmedicApi
      .listIncidents({
        status: statusFilter || undefined,
        severity: severityFilter || undefined,
      })
      .then((res) => {
        setItems(res.items);
        setError(null);
      })
      .catch((err) => setError(err instanceof Error ? err.message : "Failed to load incidents"))
      .finally(() => setLoading(false));
  }, [statusFilter, severityFilter]);

  return (
    <div className="space-y-5 max-w-6xl">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold text-slate-100">Incidents</h1>
          <p className="text-sm text-slate-400">Pipeline incidents managed by Phase 15 FastAPI backend.</p>
        </div>
        <div className="flex gap-2">
          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="bg-[#0d1322] border border-slate-700 rounded-md px-3 py-1.5 text-sm"
          >
            <option value="">All statuses</option>
            <option value="OPEN">OPEN</option>
            <option value="INVESTIGATING">INVESTIGATING</option>
            <option value="ROOT_CAUSE_IDENTIFIED">ROOT_CAUSE_IDENTIFIED</option>
            <option value="RESOLVED">RESOLVED</option>
            <option value="CLOSED">CLOSED</option>
          </select>
          <select
            value={severityFilter}
            onChange={(e) => setSeverityFilter(e.target.value)}
            className="bg-[#0d1322] border border-slate-700 rounded-md px-3 py-1.5 text-sm"
          >
            <option value="">All severities</option>
            <option value="CRITICAL">CRITICAL</option>
            <option value="HIGH">HIGH</option>
            <option value="MEDIUM">MEDIUM</option>
            <option value="LOW">LOW</option>
          </select>
        </div>
      </div>

      {error && (
        <div className="p-3 rounded-md border border-red-800 bg-red-950/40 text-red-200 text-sm">{error}</div>
      )}

      <div className="border border-slate-800 rounded-lg overflow-hidden bg-[#0d1322]">
        <table className="w-full text-sm text-left">
          <thead className="bg-slate-900/70 text-slate-400 text-xs uppercase">
            <tr>
              <th className="px-4 py-3">Title</th>
              <th className="px-4 py-3">Pipeline</th>
              <th className="px-4 py-3">Severity</th>
              <th className="px-4 py-3">Status</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-800">
            {loading && (
              <tr>
                <td colSpan={4} className="px-4 py-6 text-slate-400 text-center">Loading incidents...</td>
              </tr>
            )}
            {!loading && items.length === 0 && (
              <tr>
                <td colSpan={4} className="px-4 py-6 text-slate-400 text-center">No incidents found.</td>
              </tr>
            )}
            {items.map((inc) => (
              <tr key={inc.id} className="hover:bg-slate-800/40">
                <td className="px-4 py-3">
                  <Link href={`/incidents/${inc.id}`} className="text-emerald-300 hover:underline font-medium">
                    {inc.title}
                  </Link>
                </td>
                <td className="px-4 py-3 text-slate-300">{inc.source_pipeline}</td>
                <td className="px-4 py-3">
                  <span className="px-2 py-0.5 rounded text-xs bg-slate-800 text-slate-200">{inc.severity}</span>
                </td>
                <td className="px-4 py-3 text-slate-300">{inc.status}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

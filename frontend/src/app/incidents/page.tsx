"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { driftmedicApi, type Incident } from "@/lib/api";

const PAGE_SIZE = 20;

export default function IncidentsPage() {
  const [items, setItems] = useState<Incident[]>([]);
  const [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [statusFilter, setStatusFilter] = useState("");
  const [severityFilter, setSeverityFilter] = useState("");
  const [search, setSearch] = useState("");

  useEffect(() => {
    setLoading(true);
    driftmedicApi
      .listIncidents({
        status: statusFilter || undefined,
        severity: severityFilter || undefined,
        limit: PAGE_SIZE,
        offset,
      })
      .then((res) => {
        setItems(res.items);
        setTotal(res.total);
        setError(null);
      })
      .catch((err) => setError(err instanceof Error ? err.message : "Failed to load incidents"))
      .finally(() => setLoading(false));
  }, [statusFilter, severityFilter, offset]);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return items;
    return items.filter(
      (inc) =>
        inc.title.toLowerCase().includes(q) ||
        inc.source_pipeline.toLowerCase().includes(q) ||
        (inc.external_id ?? "").toLowerCase().includes(q),
    );
  }, [items, search]);

  return (
    <div className="space-y-5 max-w-6xl">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold text-slate-100">Incidents</h1>
          <p className="text-sm text-slate-400">
            Persisted and seeded reference incidents managed by the FastAPI backend. Ephemeral{" "}
            <Link href="/lab" className="text-emerald-300 hover:underline">
              Interactive Lab
            </Link>{" "}
            runs are <strong>never</strong> stored here.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <input
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Filter page by title or pipeline..."
            className="bg-[#0d1322] border border-slate-700 rounded-md px-3 py-1.5 text-sm placeholder:text-slate-500"
          />
          <select
            value={statusFilter}
            onChange={(e) => {
              setOffset(0);
              setStatusFilter(e.target.value);
            }}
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
            onChange={(e) => {
              setOffset(0);
              setSeverityFilter(e.target.value);
            }}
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

      <div className="border border-slate-800 rounded-lg overflow-x-auto bg-[#0d1322]">
        <table className="w-full text-sm text-left min-w-[560px]">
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
            {!loading && filtered.length === 0 && (
              <tr>
                <td colSpan={4} className="px-4 py-6 text-slate-400 text-center">No incidents found.</td>
              </tr>
            )}
            {!loading &&
              filtered.map((inc) => (
                <tr key={inc.id} className="hover:bg-slate-800/40">
                  <td className="px-4 py-3">
                    <div className="flex flex-wrap items-center gap-2">
                      <Link href={`/incidents/${inc.id}`} className="text-emerald-300 hover:underline font-medium">
                        {inc.title}
                      </Link>
                      {inc.external_id?.startsWith("demo-inc-") && (
                        <span className="px-1.5 py-0.5 rounded text-[10px] font-medium bg-amber-950/60 text-amber-300 border border-amber-800/70">
                          SEEDED
                        </span>
                      )}
                    </div>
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

      <div className="flex items-center justify-between text-xs text-slate-400">
        <span>
          Showing {items.length === 0 ? 0 : offset + 1}–{Math.min(offset + items.length, total)} of {total}
        </span>
        <div className="flex gap-2">
          <button
            type="button"
            disabled={offset === 0}
            onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
            className="px-3 py-1.5 rounded border border-slate-700 disabled:opacity-40 hover:bg-slate-800"
          >
            Previous
          </button>
          <button
            type="button"
            disabled={offset + PAGE_SIZE >= total}
            onClick={() => setOffset(offset + PAGE_SIZE)}
            className="px-3 py-1.5 rounded border border-slate-700 disabled:opacity-40 hover:bg-slate-800"
          >
            Next
          </button>
        </div>
      </div>
    </div>
  );
}

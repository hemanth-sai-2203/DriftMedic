"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { driftmedicApi, type DashboardSummary } from "@/lib/api";

export default function OverviewPage() {
  const [summary, setSummary] = useState<DashboardSummary | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    driftmedicApi
      .getDashboardSummary()
      .then((data) => {
        setSummary(data);
        setError(null);
      })
      .catch((err) => setError(err instanceof Error ? err.message : "Backend unavailable"))
      .finally(() => setLoading(false));
  }, []);

  return (
    <div className="space-y-6 max-w-6xl">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-semibold text-slate-100">Overview</h1>
          <p className="text-sm text-slate-400">
            Real-time counts from the DriftMedic FastAPI backend. No fabricated metrics.
          </p>
        </div>
        <Link
          href="/incidents"
          className="px-3.5 py-2 rounded-md bg-emerald-600 hover:bg-emerald-500 text-white text-sm font-medium"
        >
          View Incidents
        </Link>
      </div>

      {loading && <div className="text-sm text-slate-400">Loading backend summary...</div>}
      {error && (
        <div className="p-4 rounded-lg border border-amber-800 bg-amber-950/40 text-amber-200 text-sm">
          <div className="font-medium">Backend unavailable</div>
          <div className="text-xs mt-1 text-amber-300/80">
            {error} — Start FastAPI on <code>NEXT_PUBLIC_API_BASE_URL</code> to load live counts.
          </div>
        </div>
      )}

      {summary && (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          <StatCard label="Total Incidents" value={summary.total_incidents} />
          <StatCard label="Open Incidents" value={summary.by_status["OPEN"] ?? 0} accent="text-amber-300" />
          <StatCard label="RCA Analyses" value={summary.total_analyses} accent="text-emerald-300" />
          <StatCard label="Active Investigations" value={summary.active_investigations} accent="text-sky-300" />
        </div>
      )}

      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        <QuickLink
          href="/lineage"
          title="SQL & Column Lineage"
          desc="Inspect actual Phase 13 SQLGlot model dependencies and blast radius."
        />
        <QuickLink
          href="/investigations"
          title="Agentic Investigations"
          desc="Bounded Phase 16 LangGraph workflows backed by authoritative Phase 14 RCA."
        />
        <QuickLink
          href="/remediation"
          title="Branch Remediation"
          desc="Controlled Phase 17 proposal, verification, approval, and draft PR lifecycle."
        />
      </div>
    </div>
  );
}

function StatCard({ label, value, accent = "text-slate-100" }: { label: string; value: number; accent?: string }) {
  return (
    <div className="p-4 rounded-lg border border-slate-800 bg-[#0d1322]">
      <div className="text-xs text-slate-400">{label}</div>
      <div className={`text-3xl font-semibold mt-1 ${accent}`}>{value}</div>
    </div>
  );
}

function QuickLink({ href, title, desc }: { href: string; title: string; desc: string }) {
  return (
    <Link
      href={href}
      className="p-4 rounded-lg border border-slate-800 bg-[#0d1322] hover:border-slate-700 transition-colors block"
    >
      <div className="font-medium text-slate-100">{title}</div>
      <div className="text-xs text-slate-400 mt-1">{desc}</div>
    </Link>
  );
}

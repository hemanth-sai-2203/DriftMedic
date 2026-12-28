"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { driftmedicApi, type DashboardSummary } from "@/lib/api";

export default function OverviewPage() {
  const [summary, setSummary] = useState<DashboardSummary | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [errorTitle, setErrorTitle] = useState<string>("Backend unavailable");
  const [loading, setLoading] = useState(true);

  const loadSummary = useCallback(() => {
    setLoading(true);
    setError(null);
    driftmedicApi
      .getDashboardSummary()
      .then((data) => {
        setSummary(data);
      })
      .catch(async (err) => {
        const msg = err instanceof Error ? err.message : "Failed to reach API";
        try {
          await driftmedicApi.checkHealthLive();
          setErrorTitle("Backend online · database unavailable");
          setError(`FastAPI responded on /health/live, but /api/v1/dashboard/summary failed: ${msg}`);
        } catch {
          setErrorTitle("Backend unreachable");
          setError(msg);
        }
      })
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => {
    loadSummary();
  }, [loadSummary]);

  return (
    <div className="space-y-6 max-w-6xl">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="space-y-1.5 max-w-3xl">
          <h1 className="text-2xl font-semibold text-slate-100">DriftMedic Overview</h1>
          <p className="text-sm text-slate-300">
            An engineering workbench for detecting silent data-quality regressions, tracing their root
            causes and evaluating safe analytics pipeline remediation.
          </p>
          <p className="text-xs font-mono text-slate-400">
            Data Pipeline → Data Quality → Statistical Detection → SQL Lineage → Root-Cause Analysis → Remediation
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Link
            href="/lab"
            className="px-4 py-2 rounded-md bg-emerald-600 hover:bg-emerald-500 text-white text-sm font-medium"
          >
            Try Interactive Lab
          </Link>
          <Link
            href="/incidents"
            className="px-3.5 py-2 rounded-md border border-slate-700 hover:bg-slate-800 text-slate-200 text-sm font-medium"
          >
            View Incidents
          </Link>
        </div>
      </div>

      {summary?.public_demo_mode && (
        <div className="p-3.5 rounded-lg border border-sky-800/70 bg-sky-950/30 text-sky-200 text-xs">
          <strong>Operating Mode: Public Demo (Read-Only Core API)</strong> — Persistent writes to incidents
          and analyses are blocked server-side. Synthetic scenario execution is available in{" "}
          <Link href="/lab" className="underline text-sky-100">
            /lab
          </Link>{" "}
          only when <code className="font-mono">PUBLIC_INTERACTIVE_LAB_ENABLED=true</code>.
        </div>
      )}

      {loading && <div className="text-sm text-slate-400">Loading backend summary...</div>}
      {error && (
        <div className="p-4 rounded-lg border border-amber-800 bg-amber-950/40 text-amber-200 text-sm flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="font-medium">{errorTitle}</div>
            <div className="text-xs mt-1 text-amber-300/80">{error}</div>
          </div>
          <button
            type="button"
            onClick={loadSummary}
            className="px-3 py-1.5 rounded border border-amber-700 hover:bg-amber-900/40 text-xs font-medium"
          >
            Retry
          </button>
        </div>
      )}

      {summary && (
        <>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
            <StatCard label="Total Incidents" value={summary.total_incidents} />
            <StatCard label="Open Incidents" value={summary.by_status["OPEN"] ?? 0} accent="text-amber-300" />
            <StatCard label="RCA Analyses" value={summary.total_analyses} accent="text-emerald-300" />
            <StatCard label="Investigations" value={summary.total_investigations} accent="text-sky-300" />
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <BreakdownCard title="By Status" entries={summary.by_status} />
            <BreakdownCard title="By Severity" entries={summary.by_severity} />
          </div>
        </>
      )}

      <div className="p-4 rounded-lg border border-slate-800 bg-[#0d1322] flex flex-wrap items-center justify-between gap-3">
        <div className="space-y-1">
          <div className="flex items-center gap-2">
            <span className="px-1.5 py-0.5 rounded text-[10px] font-medium bg-amber-950/60 text-amber-300 border border-amber-800/70">
              SEEDED REFERENCE INCIDENT
            </span>
            <span className="text-sm font-medium text-slate-100">Unit Price Scale Regression (demo-inc-price-scale-001)</span>
          </div>
          <p className="text-xs text-slate-400">
            Pre-loaded reference record in PostgreSQL illustrating persisted evidence and Phase 14 RCA. Not a newly generated live detection.
          </p>
        </div>
        <div className="flex gap-2 text-xs">
          <Link href="/incidents" className="px-3 py-1.5 rounded border border-slate-700 hover:bg-slate-800 text-slate-200">
            Inspect Incidents
          </Link>
          <Link href="/lab" className="px-3 py-1.5 rounded border border-emerald-700/70 bg-emerald-950/30 hover:bg-emerald-900/40 text-emerald-300">
            Run Live Synthetic Lab
          </Link>
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
        <QuickLink
          href="/lab"
          title="Interactive Lab"
          desc="Execute 6 allowlisted synthetic scenarios through Phases 11–14 offline engines."
        />
        <QuickLink
          href="/lineage"
          title="SQL & Column Lineage"
          desc="Inspect actual Phase 13 SQLGlot model dependencies and column blast radius."
        />
        <QuickLink
          href="/remediation"
          title="Patch Validator"
          desc="Run stateless SQLGlot AST, destructive-SQL, and masking checks on dbt models."
        />
        <QuickLink
          href="/evaluation"
          title="Evaluation Evidence"
          desc="Verified Phase 11–13 metrics, control catalogue, and Real vs. Mocked matrix."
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

function BreakdownCard({ title, entries }: { title: string; entries: Record<string, number> }) {
  const rows = Object.entries(entries).sort(([a], [b]) => a.localeCompare(b));
  return (
    <div className="p-4 rounded-lg border border-slate-800 bg-[#0d1322] space-y-2">
      <div className="text-xs uppercase tracking-wide text-slate-400">{title}</div>
      {rows.length === 0 ? (
        <div className="text-xs text-slate-500">No records yet.</div>
      ) : (
        <div className="space-y-1.5 text-sm">
          {rows.map(([k, v]) => (
            <div key={k} className="flex items-center justify-between">
              <span className="font-mono text-xs text-slate-300">{k}</span>
              <span className="font-medium text-slate-100">{v}</span>
            </div>
          ))}
        </div>
      )}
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

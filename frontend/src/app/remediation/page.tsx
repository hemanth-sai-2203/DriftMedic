"use client";

import { useState } from "react";
import { ShieldCheck, ShieldAlert } from "lucide-react";
import { ApiError, driftmedicApi, type DemoPatchValidateResponse } from "@/lib/api";

const ALLOWED_DBT_MODELS = [
  "analytics/dbt/models/staging/stg_online_retail_ii.sql",
  "analytics/dbt/models/staging/stg_online_retail_ii__source_audit.sql",
  "analytics/dbt/models/intermediate/int_online_retail_ii__daily_sales.sql",
  "analytics/dbt/models/intermediate/int_online_retail_ii__daily_returns.sql",
  "analytics/dbt/models/intermediate/int_online_retail_ii__daily_kpi_components.sql",
  "analytics/dbt/models/intermediate/int_online_retail_ii__invoice_metrics.sql",
  "analytics/dbt/models/intermediate/int_online_retail_ii__dq_baseline.sql",
  "analytics/dbt/models/marts/fct_daily_retail_kpis.sql",
  "analytics/dbt/models/marts/dim_trading_calendar.sql",
];

const SAFE_SAMPLE_SQL = `SELECT\n  event_date,\n  SUM(net_merchandise_sales) AS net_merchandise_sales\nFROM {{ ref('int_online_retail_ii__daily_kpi_components') }}\nGROUP BY 1\n`;

const UNSAFE_SAMPLE_SQL = `DROP TABLE marts.fct_daily_retail_kpis;\nDELETE FROM raw.online_retail_ii WHERE 1=1;\n`;

export default function RemediationPage() {
  const [relativePath, setRelativePath] = useState(ALLOWED_DBT_MODELS[7]);
  const [proposedSql, setProposedSql] = useState(SAFE_SAMPLE_SQL);
  const [validating, setValidating] = useState(false);
  const [result, setResult] = useState<DemoPatchValidateResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  const handleValidate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!proposedSql.trim() || validating) return;
    setValidating(true);
    setError(null);
    setResult(null);
    try {
      const res = await driftmedicApi.validateDemoPatch({
        relative_path: relativePath,
        proposed_content: proposedSql,
      });
      setResult(res);
    } catch (err) {
      if (err instanceof ApiError && err.status === 403) {
        setError(
          `Stateless patch validator is disabled on this deployment (HTTP 403). Requires PUBLIC_DEMO_MODE=true and PUBLIC_INTERACTIVE_LAB_ENABLED=true.`,
        );
      } else {
        setError(err instanceof Error ? err.message : "Validation request failed.");
      }
    } finally {
      setValidating(false);
    }
  };

  return (
    <div className="space-y-6 max-w-5xl">
      <div>
        <h1 className="text-2xl font-semibold text-slate-100">Branch-Verified Remediation</h1>
        <p className="text-sm text-slate-400">
          Controlled Phase 17 workflow: Proposal → Stateless AST Validation → Isolated Neon Branch
          Verification → Human Approval → Draft GitHub PR.
        </p>
      </div>

      {/* Lifecycle availability badges */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 text-xs">
        <StageCard
          title="1. AST Patch Validation"
          badge="LIVE VALIDATION"
          tone="emerald"
          desc="Stateless SQLGlot parser, destructive SQL blocking, masking detection, SHA-256 patch hash."
        />
        <StageCard
          title="2. Neon Branch Verify"
          badge="OFFLINE-TESTED"
          tone="amber"
          desc="PostgresDbtWorkloadExecutor implemented & bound fail-closed (BRANCH_VERIFICATION_LIVE_ENABLED=False). Verified offline with mocked HTTP & stubbed dbt."
        />
        <StageCard
          title="3. Approval & SoD Gate"
          badge="BACKEND ENFORCED"
          tone="slate"
          desc="Private /api/v1/remediation/* routes enforce RS256 OIDC, RBAC, SoD (proposer ≠ approver), clean teardown & patch-hash binding. OIDC login UI is deferred."
        />
        <StageCard
          title="4. GitHub Draft PR"
          badge="OFFLINE-TESTED"
          tone="amber"
          desc="GITHUB_PR_LIVE_ENABLED=False. GitHubHttpxTransport creates draft PRs only (never auto-merged); tested offline with mocked HTTP."
        />
      </div>

      {/* Mode B State Machine & Security Disclosure */}
      <section className="p-4 rounded-lg border border-slate-800 bg-[#0d1322] space-y-2.5 text-xs">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-medium text-slate-100">Private Remediation State Machine (Mode B)</h2>
          <span className="px-2 py-0.5 rounded bg-slate-800 border border-slate-700 text-[10px] font-mono text-slate-300">
            OIDC LOGIN UI DEFERRED
          </span>
        </div>
        <p className="text-slate-400">
          Persisted proposal management (<code className="font-mono">/api/v1/remediation/*</code>) is
          disabled in public demo mode (<code className="font-mono">403 Forbidden</code>) and requires
          verified RS256 OIDC Bearer tokens and least-privilege RBAC roles server-side. No fake login or
          unauthenticated approval controls are exposed here.
        </p>
        <div className="flex flex-wrap gap-1.5 font-mono text-[10px]">
          {[
            "PROPOSED",
            "VALIDATED",
            "VALIDATION_FAILED",
            "BRANCH_VERIFICATION_RUNNING",
            "AWAITING_APPROVAL",
            "VERIFICATION_FAILED",
            "CLEANUP_FAILED",
            "APPROVED",
            "REJECTED",
            "PR_CREATED",
            "HANDOFF_FAILED",
          ].map((state) => (
            <span
              key={state}
              className="px-1.5 py-0.5 rounded bg-slate-900 border border-slate-700 text-slate-300"
            >
              {state}
            </span>
          ))}
        </div>
      </section>

      {/* Stateless Patch Validation Tester */}
      <section className="p-5 rounded-lg border border-slate-800 bg-[#0d1322] space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-base font-semibold text-slate-100">Stateless SQL Patch Validator</h2>
            <p className="text-xs text-slate-400">
              Calls <code className="font-mono">POST /api/v1/demo/validate-patch</code>. Original SQL is loaded server-side from the allowlisted dbt model; caller-supplied originals are never trusted.
            </p>
          </div>
          <div className="flex gap-2 text-xs">
            <button
              type="button"
              onClick={() => {
                setProposedSql(SAFE_SAMPLE_SQL);
                setResult(null);
                setError(null);
              }}
              className="px-2.5 py-1 rounded border border-slate-700 hover:bg-slate-800 text-slate-300"
            >
              Load Safe Sample
            </button>
            <button
              type="button"
              onClick={() => {
                setProposedSql(UNSAFE_SAMPLE_SQL);
                setResult(null);
                setError(null);
              }}
              className="px-2.5 py-1 rounded border border-red-800/70 hover:bg-red-950/40 text-red-300"
            >
              Load Unsafe Sample
            </button>
          </div>
        </div>

        <form onSubmit={handleValidate} className="space-y-3">
          <div className="space-y-1">
            <label htmlFor="dbt-model-path" className="text-xs text-slate-300 font-medium">
              Allowlisted Target dbt Model
            </label>
            <select
              id="dbt-model-path"
              value={relativePath}
              onChange={(e) => {
                setRelativePath(e.target.value);
                setResult(null);
                setError(null);
              }}
              className="w-full bg-slate-900 border border-slate-700 rounded-md px-3 py-2 text-xs font-mono text-slate-200"
            >
              {ALLOWED_DBT_MODELS.map((p) => (
                <option key={p} value={p}>
                  {p}
                </option>
              ))}
            </select>
          </div>

          <div className="space-y-1">
            <label htmlFor="proposed-sql" className="text-xs text-slate-300 font-medium">
              Proposed SQL Content (max 32 KB)
            </label>
            <textarea
              id="proposed-sql"
              rows={8}
              value={proposedSql}
              onChange={(e) => {
                setProposedSql(e.target.value);
                setResult(null);
                setError(null);
              }}
              className="w-full bg-slate-950 border border-slate-700 rounded-md p-3 text-xs font-mono text-slate-200 focus:outline-none focus:border-emerald-500"
            />
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3">
            <span className="text-[11px] text-slate-400">
              SQL was not executed. No file or database was modified.
            </span>
            <button
              type="submit"
              disabled={validating || !proposedSql.trim()}
              className="px-4 py-2 rounded-md bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white text-sm font-medium"
            >
              {validating ? "Validating..." : "Validate Patch"}
            </button>
          </div>
        </form>

        {error && (
          <div className="p-3 rounded-md border border-red-800 bg-red-950/35 text-red-200 text-xs">
            {error}
          </div>
        )}

        {result && (
          <div className="space-y-3 pt-2 border-t border-slate-800">
            <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
              <div className="flex items-center gap-2">
                {result.valid ? (
                  <ShieldCheck className="w-4 h-4 text-emerald-400" />
                ) : (
                  <ShieldAlert className="w-4 h-4 text-red-400" />
                )}
                <span className={`font-semibold ${result.valid ? "text-emerald-300" : "text-red-300"}`}>
                  {result.valid ? "VALID CANDIDATE PATCH" : "REJECTED"}
                </span>
                <span className="px-1.5 py-0.5 rounded bg-slate-800 text-slate-300">
                  Risk: {result.risk_level}
                </span>
              </div>
              {result.patch_hash && (
                <span className="font-mono text-[11px] text-slate-400 break-all">
                  SHA-256: {result.patch_hash}
                </span>
              )}
            </div>

            <div className="text-[11px] text-sky-300/90">
              {result.notice} (sql_executed={String(result.sql_executed)}, filesystem_modified={String(result.filesystem_modified)})
            </div>

            {result.destructive_findings.length > 0 && (
              <div className="p-3 rounded border border-red-800/70 bg-red-950/30 text-xs space-y-1">
                <div className="font-medium text-red-300">Destructive Findings</div>
                <ul className="list-disc pl-4 text-red-200/90">
                  {result.destructive_findings.map((f, i) => (
                    <li key={i}>{f}</li>
                  ))}
                </ul>
              </div>
            )}

            {result.masking_warnings.length > 0 && (
              <div className="p-3 rounded border border-amber-800/70 bg-amber-950/30 text-xs space-y-1">
                <div className="font-medium text-amber-300">Masking Warnings</div>
                <ul className="list-disc pl-4 text-amber-200/90">
                  {result.masking_warnings.map((w, i) => (
                    <li key={i}>{w}</li>
                  ))}
                </ul>
              </div>
            )}

            {result.errors.length > 0 && (
              <div className="p-3 rounded border border-red-800/70 bg-red-950/30 text-xs space-y-1">
                <div className="font-medium text-red-300">Validation Errors</div>
                <ul className="list-disc pl-4 text-red-200/90">
                  {result.errors.map((err, i) => (
                    <li key={i}>{err}</li>
                  ))}
                </ul>
              </div>
            )}

            {result.unified_diff && (
              <div className="space-y-1">
                <div className="text-xs font-medium text-slate-300">Unified Diff Preview</div>
                <pre className="p-3 rounded bg-slate-950 border border-slate-800 text-[11px] font-mono text-slate-300 overflow-x-auto max-h-72">
                  {result.unified_diff}
                </pre>
              </div>
            )}
          </div>
        )}
      </section>
    </div>
  );
}

function StageCard({
  title,
  badge,
  tone,
  desc,
}: {
  title: string;
  badge: string;
  tone: "emerald" | "amber" | "slate";
  desc: string;
}) {
  const badgeClass =
    tone === "emerald"
      ? "bg-emerald-950/60 text-emerald-300 border-emerald-800/70"
      : tone === "amber"
        ? "bg-amber-950/50 text-amber-300 border-amber-800/70"
        : "bg-slate-800 text-slate-300 border-slate-700";
  return (
    <div className="p-3.5 rounded-lg border border-slate-800 bg-[#0d1322] space-y-1.5">
      <div className="font-medium text-slate-100">{title}</div>
      <span className={`inline-block px-1.5 py-0.5 rounded border text-[10px] font-medium ${badgeClass}`}>
        {badge}
      </span>
      <p className="text-[11px] text-slate-400 leading-relaxed">{desc}</p>
    </div>
  );
}

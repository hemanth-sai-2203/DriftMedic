"use client";

import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Check, Copy, ExternalLink, Play, RefreshCw } from "lucide-react";
import {
  ApiError,
  driftmedicApi,
  type DemoMonitorFinding,
  type DemoRuleFinding,
  type DemoRunResult,
  type DemoScenarioInfo,
} from "@/lib/api";

type ExecState = "Ready" | "Running" | "Completed" | "Failed";

function statusTone(status: string): string {
  const s = status.toUpperCase();
  if (s === "FAIL" || s === "ANOMALY" || s === "FAILED") {
    return "bg-red-950/60 text-red-300 border border-red-800/70";
  }
  if (s === "PASS" || s === "NORMAL" || s === "CLEAN" || s === "COMPLETED" || s === "AVAILABLE") {
    return "bg-emerald-950/60 text-emerald-300 border border-emerald-800/70";
  }
  if (s === "DEFERRED" || s === "INSUFFICIENT_DATA") {
    return "bg-slate-800/90 text-slate-300 border border-slate-700";
  }
  if (s === "DIAGNOSED" || s === "INFORMATIONAL") {
    return "bg-sky-950/60 text-sky-300 border border-sky-800/70";
  }
  return "bg-amber-950/50 text-amber-300 border border-amber-800/70";
}

function formatVal(val: unknown): string {
  if (val === null || val === undefined) return "unavailable";
  if (typeof val === "number") {
    if (!Number.isFinite(val)) return String(val);
    return Number.isInteger(val) ? val.toLocaleString() : val.toFixed(4);
  }
  if (typeof val === "boolean") return val ? "true" : "false";
  if (typeof val === "string") return val;
  return JSON.stringify(val);
}

function toFiniteNumber(val: unknown): number | null {
  if (typeof val === "number" && Number.isFinite(val)) return val;
  if (typeof val === "string" && val.trim() !== "") {
    const n = Number(val);
    if (Number.isFinite(n)) return n;
  }
  return null;
}

function describeLabError(err: unknown): string {
  if (err instanceof ApiError) {
    if (err.status === 403) {
      return `Interactive Lab is disabled on this deployment (HTTP 403). ${err.message}`;
    }
    if (err.status === 429) {
      return `Rate or concurrency limit reached (HTTP 429). Please wait a moment and retry.`;
    }
    if (err.status === 413) {
      return `Request payload too large (HTTP 413). ${err.message}`;
    }
    if (err.status === 422 || err.status === 400) {
      return `Invalid request (HTTP ${err.status}): ${err.message}`;
    }
    if (err.status === 404) {
      return `Run not found or expired from process-local cache (HTTP 404).`;
    }
    return `Server error (HTTP ${err.status}): ${err.message}`;
  }
  return err instanceof Error ? err.message : "Unexpected network error.";
}

interface ComparisonRow {
  label: string;
  unit: string;
  baseline: number | null;
  observed: number | null;
  baselineDisplay: string;
  observedDisplay: string;
  deltaDisplay: string;
  note?: string;
}

function buildComparisonRows(result: DemoRunResult): ComparisonRow[] {
  const b = result.baseline_metrics;
  const o = result.observed_metrics;

  const makeRow = (
    label: string,
    unit: string,
    baseRaw: unknown,
    obsRaw: unknown,
    opts?: { asPercent?: boolean; note?: string },
  ): ComparisonRow => {
    const bn = toFiniteNumber(baseRaw);
    const on = toFiniteNumber(obsRaw);
    const fmt = (n: number | null, raw: unknown) => {
      if (n === null) return raw === null || raw === undefined ? "NULL / unavailable" : String(raw);
      if (opts?.asPercent) return `${(n * 100).toFixed(2)}%`;
      return Number.isInteger(n) ? n.toLocaleString() : n.toLocaleString(undefined, { maximumFractionDigits: 4 });
    };
    let deltaDisplay = "—";
    if (bn !== null && on !== null) {
      const diff = on - bn;
      const sign = diff > 0 ? "+" : "";
      if (opts?.asPercent) {
        deltaDisplay = `${sign}${(diff * 100).toFixed(2)} pp`;
      } else {
        deltaDisplay = `${sign}${Number.isInteger(diff) ? diff.toLocaleString() : diff.toFixed(2)}`;
      }
    }
    return {
      label,
      unit,
      baseline: bn,
      observed: on,
      baselineDisplay: fmt(bn, baseRaw),
      observedDisplay: fmt(on, obsRaw),
      deltaDisplay,
      note: opts?.note,
    };
  };

  const rows: ComparisonRow[] = [
    makeRow("Total Rows", "rows", b.total_rows, o.total_rows),
    makeRow("VALID_SALE Rows", "rows", b.valid_sale_rows, o.valid_sale_rows),
    makeRow("Customer ID NULL Count", "rows", b.customer_id_null_count, o.customer_id_null_count),
    makeRow("Customer ID NULL Rate", "%", b.customer_id_null_rate, o.customer_id_null_rate, { asPercent: true }),
  ];

  const baseClasses = b.record_class_counts ?? {};
  const obsClasses = o.record_class_counts ?? {};
  const allClassKeys = Array.from(new Set([...Object.keys(baseClasses), ...Object.keys(obsClasses)])).sort();
  for (const key of allClassKeys) {
    if (key === "VALID_SALE") continue;
    rows.push(makeRow(`Class: ${key}`, "rows", baseClasses[key] ?? 0, obsClasses[key] ?? 0));
  }

  const bk = b.kpis ?? null;
  const ok = o.kpis ?? null;
  if (bk || ok) {
    const kpiKeys = Array.from(new Set([...Object.keys(bk ?? {}), ...Object.keys(ok ?? {})])).sort();
    for (const k of kpiKeys) {
      const bv = bk ? bk[k] : null;
      const ov = ok ? ok[k] : null;
      if (typeof bv === "object" && bv !== null) continue;
      if (typeof ov === "object" && ov !== null) continue;
      rows.push(
        makeRow(`KPI: ${k}`, "", bv, ov, {
          note: ok === null ? "KPIs intentionally NULL (never fabricated as 0)" : undefined,
        }),
      );
    }
  }

  return rows;
}

function InteractiveLabContent() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const runIdParam = searchParams.get("run");

  const [scenarios, setScenarios] = useState<DemoScenarioInfo[]>([]);
  const [scenariosLoading, setScenariosLoading] = useState(true);
  const [scenariosError, setScenariosError] = useState<string | null>(null);
  const [labDisabled, setLabDisabled] = useState(false);

  const [selectedId, setSelectedId] = useState<string>("");
  const [execState, setExecState] = useState<ExecState>("Ready");
  const [runError, setRunError] = useState<string | null>(null);
  const [result, setResult] = useState<DemoRunResult | null>(null);
  const [reloadLoading, setReloadLoading] = useState(false);
  const [copiedId, setCopiedId] = useState(false);

  const activeRunAbortRef = useRef<AbortController | null>(null);
  const activeReloadAbortRef = useRef<AbortController | null>(null);
  const requestGenRef = useRef(0);
  const lastFreshRunIdRef = useRef<string | null>(null);

  const loadScenarios = useCallback(() => {
    const ac = new AbortController();
    setScenariosLoading(true);
    setScenariosError(null);
    setLabDisabled(false);

    driftmedicApi
      .listDemoScenarios(ac.signal)
      .then((list) => {
        setScenarios(list);
        setSelectedId((prev) => (prev && list.some((s) => s.scenario_id === prev) ? prev : list[0]?.scenario_id ?? ""));
      })
      .catch((err) => {
        if (err instanceof Error && err.name === "AbortError") return;
        if (err instanceof ApiError && err.status === 403) {
          setLabDisabled(true);
        }
        setScenariosError(describeLabError(err));
      })
      .finally(() => setScenariosLoading(false));

    return () => ac.abort();
  }, []);

  useEffect(() => {
    return loadScenarios();
  }, [loadScenarios]);

  useEffect(() => {
    if (!runIdParam) return;
    // Skip re-fetching a run that was just produced by handleRunScenario in this tab.
    if (lastFreshRunIdRef.current === runIdParam) return;

    activeReloadAbortRef.current?.abort();
    const ac = new AbortController();
    activeReloadAbortRef.current = ac;
    const gen = ++requestGenRef.current;

    setReloadLoading(true);
    setRunError(null);
    driftmedicApi
      .getDemoRun(runIdParam, ac.signal)
      .then((data) => {
        if (gen !== requestGenRef.current) return;
        lastFreshRunIdRef.current = data.run_id;
        setResult(data);
        setSelectedId(data.scenario_id);
        setExecState("Completed");
      })
      .catch((err) => {
        if (err instanceof Error && err.name === "AbortError") return;
        if (gen !== requestGenRef.current) return;
        setRunError(describeLabError(err));
        setExecState("Failed");
      })
      .finally(() => {
        if (gen === requestGenRef.current) {
          setReloadLoading(false);
        }
        if (activeReloadAbortRef.current === ac) {
          activeReloadAbortRef.current = null;
        }
      });
    return () => ac.abort();
  }, [runIdParam]);

  useEffect(() => {
    return () => {
      activeRunAbortRef.current?.abort();
      activeReloadAbortRef.current?.abort();
    };
  }, []);

  const handleRunScenario = async () => {
    if (!selectedId || execState === "Running") return;
    activeRunAbortRef.current?.abort();
    activeReloadAbortRef.current?.abort();
    const ac = new AbortController();
    activeRunAbortRef.current = ac;
    const gen = ++requestGenRef.current;

    setExecState("Running");
    setRunError(null);
    setReloadLoading(false);
    try {
      const res = await driftmedicApi.runDemoScenario(selectedId, ac.signal);
      if (gen !== requestGenRef.current) return;
      lastFreshRunIdRef.current = res.run_id;
      setResult(res);
      setSelectedId(res.scenario_id);
      setExecState("Completed");
      router.replace(`/lab?run=${encodeURIComponent(res.run_id)}`, { scroll: false });
    } catch (err) {
      if (err instanceof Error && err.name === "AbortError") return;
      if (gen !== requestGenRef.current) return;
      if (err instanceof ApiError && err.status === 403) {
        setLabDisabled(true);
      }
      setRunError(describeLabError(err));
      setExecState("Failed");
    } finally {
      if (activeRunAbortRef.current === ac) {
        activeRunAbortRef.current = null;
      }
    }
  };

  const handleCopyRunId = async () => {
    if (!result?.run_id) return;
    try {
      await navigator.clipboard.writeText(result.run_id);
      setCopiedId(true);
      setTimeout(() => setCopiedId(false), 1800);
    } catch {
      setCopiedId(false);
    }
  };

  const selectedScenario = useMemo(
    () => scenarios.find((s) => s.scenario_id === selectedId) ?? null,
    [scenarios, selectedId],
  );

  const comparisonRows = useMemo(() => (result ? buildComparisonRows(result) : []), [result]);

  return (
    <div className="space-y-6 max-w-6xl">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold text-slate-100">Interactive Lab</h1>
          <p className="text-sm text-slate-400">
            Execute allowlisted synthetic fault and control scenarios through DriftMedic&apos;s real
            Phase 11 DQ, Phase 12 statistical monitor, Phase 13 SQLGlot lineage, and Phase 14 RCA engines.
          </p>
        </div>
        <span className={`px-2.5 py-1 rounded text-xs font-medium ${statusTone(execState)}`}>
          State: {execState}
        </span>
      </div>

      <div className="p-3 rounded-lg border border-sky-800/60 bg-sky-950/25 text-sky-200 text-xs">
        <strong>Synthetic &amp; Ephemeral:</strong> Input data is a compact 264-row deterministic synthetic
        fixture (zero customer data). Runs are cached temporarily in process-local memory (1h TTL / max 100
        entries) and are <strong>not</strong> persisted incidents or production detections.
      </div>

      {labDisabled && (
        <div className="p-4 rounded-lg border border-amber-800 bg-amber-950/35 text-amber-200 text-sm space-y-1.5">
          <div className="font-medium">Interactive Lab Disabled on This Deployment</div>
          <p className="text-xs text-amber-300/90">
            The backend returned HTTP 403. Public scenario execution requires both{" "}
            <code className="font-mono">PUBLIC_DEMO_MODE=true</code> and{" "}
            <code className="font-mono">PUBLIC_INTERACTIVE_LAB_ENABLED=true</code> on the FastAPI server.
            In the default Render configuration, <code className="font-mono">PUBLIC_INTERACTIVE_LAB_ENABLED</code>{" "}
            remains <code className="font-mono">false</code> until acceptance.
          </p>
          <button
            type="button"
            onClick={loadScenarios}
            className="mt-1 inline-flex items-center gap-1.5 px-3 py-1 rounded border border-amber-700 hover:bg-amber-900/40 text-xs"
          >
            <RefreshCw className="w-3.5 h-3.5" /> Retry Check
          </button>
        </div>
      )}

      {!labDisabled && scenariosError && (
        <div className="p-4 rounded-lg border border-red-800 bg-red-950/35 text-red-200 text-sm flex flex-wrap items-center justify-between gap-3">
          <span>{scenariosError}</span>
          <button
            type="button"
            onClick={loadScenarios}
            className="px-3 py-1.5 rounded border border-red-700 hover:bg-red-900/40 text-xs font-medium"
          >
            Retry
          </button>
        </div>
      )}

      {/* Scenario Selector */}
      <section className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-300">
            1. Select Scenario
          </h2>
          <button
            type="button"
            onClick={handleRunScenario}
            disabled={labDisabled || !selectedId || execState === "Running" || scenariosLoading}
            className="inline-flex items-center gap-2 px-4 py-2 rounded-md bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 disabled:cursor-not-allowed text-white text-sm font-medium"
          >
            <Play className="w-4 h-4" />
            {execState === "Running" ? "Running Scenario..." : "Run Scenario"}
          </button>
        </div>

        {scenariosLoading ? (
          <div className="text-sm text-slate-400">Loading allowlisted scenarios from backend...</div>
        ) : scenarios.length === 0 ? (
          <div className="p-4 rounded-lg border border-slate-800 bg-[#0d1322] text-sm text-slate-400">
            No scenarios returned by backend.
          </div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3" role="radiogroup" aria-label="Available scenarios">
            {scenarios.map((sc) => {
              const isSelected = sc.scenario_id === selectedId;
              return (
                <button
                  key={sc.scenario_id}
                  type="button"
                  role="radio"
                  aria-checked={isSelected}
                  onClick={() => setSelectedId(sc.scenario_id)}
                  className={`text-left p-3.5 rounded-lg border transition-colors space-y-2 ${
                    isSelected
                      ? "border-emerald-500 bg-emerald-950/20"
                      : "border-slate-800 bg-[#0d1322] hover:border-slate-700"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono text-sm font-semibold text-slate-100">
                      {sc.scenario_id}
                    </span>
                    <div className="flex items-center gap-1.5">
                      <span
                        className={`px-1.5 py-0.5 rounded text-[10px] font-medium ${
                          sc.scenario_type === "FAULT"
                            ? "bg-red-950/60 text-red-300 border border-red-800/60"
                            : "bg-emerald-950/60 text-emerald-300 border border-emerald-800/60"
                        }`}
                      >
                        {sc.scenario_type}
                      </span>
                      <span className="px-1.5 py-0.5 rounded text-[10px] bg-slate-800 text-slate-300">
                        {sc.availability_status}
                      </span>
                    </div>
                  </div>
                  <div className="text-xs font-medium text-slate-200">{sc.name}</div>
                  <p className="text-[11px] text-slate-400 leading-relaxed">{sc.short_description}</p>
                  <div className="flex flex-wrap gap-1 pt-0.5">
                    {sc.analytical_areas.map((area) => (
                      <span key={area} className="px-1.5 py-0.5 rounded bg-slate-900 border border-slate-800 text-[10px] text-slate-400">
                        {area}
                      </span>
                    ))}
                  </div>
                </button>
              );
            })}
          </div>
        )}

        {selectedScenario && (
          <div className="text-xs text-slate-400">
            Selected: <span className="font-mono text-slate-200">{selectedScenario.scenario_id}</span> ·
            Injection layer: <span className="font-mono text-slate-300">{selectedScenario.injection_layer}</span> ·
            Category: <span className="text-slate-300">{selectedScenario.category}</span>
          </div>
        )}
      </section>

      {reloadLoading && (
        <div className="text-sm text-slate-400">Retrieving cached run from backend...</div>
      )}

      {runError && (
        <div className="p-4 rounded-lg border border-red-800 bg-red-950/35 text-red-200 text-sm">
          {runError}
        </div>
      )}

      {/* Results */}
      {result && (
        <div className="space-y-6">
          {/* Execution Summary */}
          <section className="p-4 rounded-lg border border-slate-800 bg-[#0d1322] space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="text-base font-semibold text-slate-100">
                  Execution Summary — {result.scenario_id}: {result.scenario_name}
                </h2>
                <div className="text-xs text-slate-400 mt-0.5">
                  Duration: <span className="font-mono text-slate-200">{result.duration_ms.toFixed(2)} ms</span> ·
                  Injection layer: <span className="font-mono text-slate-300">{result.injection_layer}</span> ·
                  Source: <span className="font-mono text-slate-300">{result.data_provenance.source_kind}</span>{" "}
                  ({result.data_provenance.baseline_row_count} baseline rows, real customer data:{" "}
                  {result.data_provenance.contains_real_customer_data ? "yes" : "no"})
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-2 text-xs">
                <span className={`px-2 py-0.5 rounded font-medium ${statusTone(result.execution_status)}`}>
                  {result.execution_status}
                </span>
                <span className={`px-2 py-0.5 rounded font-medium ${statusTone(result.dq_overall_status)}`}>
                  DQ: {result.dq_overall_status}
                </span>
                <span className={`px-2 py-0.5 rounded font-medium ${statusTone(result.rca_status)}`}>
                  RCA: {result.rca_status}
                </span>
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-slate-800/80 text-xs">
              <div className="flex items-center gap-2">
                <span className="text-slate-400">Run ID:</span>
                <code className="font-mono text-emerald-300 bg-slate-900 px-2 py-0.5 rounded">
                  {result.run_id}
                </code>
                <button
                  type="button"
                  onClick={handleCopyRunId}
                  className="inline-flex items-center gap-1 px-2 py-0.5 rounded border border-slate-700 hover:bg-slate-800 text-slate-300"
                  aria-label="Copy run ID"
                >
                  {copiedId ? <Check className="w-3 h-3 text-emerald-400" /> : <Copy className="w-3 h-3" />}
                  {copiedId ? "Copied" : "Copy"}
                </button>
              </div>
              <span className="text-[11px] text-slate-500">
                Fixture SHA-256: {result.data_provenance.fixture_sha256.slice(0, 16)}…
              </span>
            </div>
            <div className="text-[11px] text-slate-400">{result.ephemeral_cache_notice}</div>
          </section>

          {/* Baseline vs Observed */}
          <section className="p-4 rounded-lg border border-slate-800 bg-[#0d1322] space-y-3">
            <h2 className="text-base font-medium text-slate-100">Baseline vs. Observed Metrics</h2>
            <div className="overflow-x-auto">
              <table className="w-full text-xs text-left min-w-[600px]">
                <thead className="text-slate-400 border-b border-slate-800 uppercase text-[11px]">
                  <tr>
                    <th className="py-2 pr-3">Metric</th>
                    <th className="py-2 pr-3 text-right">Baseline</th>
                    <th className="py-2 pr-3 text-right">Observed</th>
                    <th className="py-2 pr-3 text-right">Delta</th>
                    <th className="py-2 w-40">Comparison</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/60">
                  {comparisonRows.map((row) => {
                    const maxVal =
                      row.baseline !== null && row.observed !== null
                        ? Math.max(Math.abs(row.baseline), Math.abs(row.observed), 1e-9)
                        : null;
                    const basePct = maxVal && row.baseline !== null ? (Math.abs(row.baseline) / maxVal) * 100 : 0;
                    const obsPct = maxVal && row.observed !== null ? (Math.abs(row.observed) / maxVal) * 100 : 0;
                    const changed = row.baseline !== null && row.observed !== null && row.baseline !== row.observed;
                    return (
                      <tr key={row.label}>
                        <td className="py-2 pr-3 text-slate-200">
                          <div>{row.label}</div>
                          {row.note && <div className="text-[10px] text-amber-300/80">{row.note}</div>}
                        </td>
                        <td className="py-2 pr-3 text-right font-mono text-slate-300">{row.baselineDisplay}</td>
                        <td className={`py-2 pr-3 text-right font-mono ${changed ? "text-amber-300 font-medium" : "text-slate-300"}`}>
                          {row.observedDisplay}
                        </td>
                        <td className={`py-2 pr-3 text-right font-mono ${changed ? "text-amber-300" : "text-slate-500"}`}>
                          {row.deltaDisplay}
                        </td>
                        <td className="py-2">
                          {maxVal !== null ? (
                            <div className="space-y-1">
                              <div className="h-1.5 rounded bg-slate-800 overflow-hidden" title={`Baseline: ${row.baselineDisplay}`}>
                                <div className="h-full bg-slate-400" style={{ width: `${basePct}%` }} />
                              </div>
                              <div className="h-1.5 rounded bg-slate-800 overflow-hidden" title={`Observed: ${row.observedDisplay}`}>
                                <div
                                  className={`h-full ${changed ? "bg-amber-400" : "bg-emerald-500"}`}
                                  style={{ width: `${obsPct}%` }}
                                />
                              </div>
                            </div>
                          ) : (
                            <span className="text-[10px] text-slate-500">unavailable</span>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </section>

          {/* Phase 11 DQ Rules */}
          <section className="p-4 rounded-lg border border-slate-800 bg-[#0d1322] space-y-3">
            <h2 className="text-base font-medium text-slate-100">
              Data Quality Rules — Phase 11 ({result.dq_rules.length})
            </h2>
            <div className="overflow-x-auto">
              <table className="w-full text-xs text-left min-w-[680px]">
                <thead className="text-slate-400 border-b border-slate-800 uppercase text-[11px]">
                  <tr>
                    <th className="py-2 pr-3">Rule ID</th>
                    <th className="py-2 pr-3">Status</th>
                    <th className="py-2 pr-3">Observed</th>
                    <th className="py-2 pr-3">Expected</th>
                    <th className="py-2">Explanation</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/60">
                  {result.dq_rules.map((rule: DemoRuleFinding) => (
                    <tr key={rule.rule_id} className="align-top">
                      <td className="py-2 pr-3">
                        <div className="font-mono text-slate-200">{rule.rule_id}</div>
                        <div className="text-[10px] text-slate-500">{rule.metric_group}</div>
                      </td>
                      <td className="py-2 pr-3">
                        <span className={`px-1.5 py-0.5 rounded text-[10px] font-medium ${statusTone(rule.status)}`}>
                          {rule.status}
                        </span>
                      </td>
                      <td className="py-2 pr-3 font-mono text-slate-300">{formatVal(rule.observed_value)}</td>
                      <td className="py-2 pr-3 font-mono text-slate-400">
                        {rule.comparison_operator ? `${rule.comparison_operator} ` : ""}
                        {formatVal(rule.expected_value)}
                      </td>
                      <td className="py-2 text-slate-300">{rule.explanation}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>

          {/* Phase 12 Statistical Monitors */}
          <section className="p-4 rounded-lg border border-slate-800 bg-[#0d1322] space-y-3">
            <h2 className="text-base font-medium text-slate-100">
              Statistical Anomaly Monitors — Phase 12 ({result.statistical_monitors.length})
            </h2>
            <div className="overflow-x-auto">
              <table className="w-full text-xs text-left min-w-[700px]">
                <thead className="text-slate-400 border-b border-slate-800 uppercase text-[11px]">
                  <tr>
                    <th className="py-2 pr-3">Monitor</th>
                    <th className="py-2 pr-3">Decision</th>
                    <th className="py-2 pr-3">Observed / Baseline</th>
                    <th className="py-2 pr-3">Score / Threshold</th>
                    <th className="py-2 pr-3">Sample</th>
                    <th className="py-2">Interpretation</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/60">
                  {result.statistical_monitors.map((m: DemoMonitorFinding) => (
                    <tr key={m.monitor_id} className="align-top">
                      <td className="py-2 pr-3">
                        <div className="font-mono text-slate-200">{m.monitor_id}</div>
                        <div className="text-[10px] text-slate-500">{m.metric_name}</div>
                      </td>
                      <td className="py-2 pr-3">
                        <span className={`px-1.5 py-0.5 rounded text-[10px] font-medium ${statusTone(m.status)}`}>
                          {m.status}
                        </span>
                      </td>
                      <td className="py-2 pr-3 font-mono text-slate-300">
                        <div>{formatVal(m.observed_value)}</div>
                        <div className="text-[10px] text-slate-500">base: {formatVal(m.baseline_value)}</div>
                      </td>
                      <td className="py-2 pr-3 font-mono text-slate-300">
                        <div>
                          {formatVal(m.score)}{" "}
                          <span className="text-[10px] text-slate-500">({m.score_type})</span>
                        </div>
                        <div className="text-[10px] text-slate-500">thresh: {formatVal(m.threshold)}</div>
                      </td>
                      <td className="py-2 pr-3 font-mono text-slate-400">
                        {m.sample_size} / {m.min_required_sample_size}
                      </td>
                      <td className="py-2 text-slate-300">{m.explanation ?? "Within baseline threshold."}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>

          {/* Phase 14 Deterministic RCA */}
          <section className="p-4 rounded-lg border border-slate-800 bg-[#0d1322] space-y-3">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <h2 className="text-base font-medium text-slate-100">
                Root-Cause Analysis — Phase 14 ({result.rca_status})
              </h2>
              <span className="text-[11px] text-slate-400">
                Heuristic ranking scores — not calibrated probabilities
              </span>
            </div>
            <div className="text-xs text-slate-300">
              {result.rca_summary}{" "}
              <span className="text-slate-400">(Origin: {result.rca_source_vs_transformation})</span>
            </div>

            {result.rca_candidates.length === 0 ? (
              <div className="text-xs text-slate-400">
                No fault candidates ranked (control or clean result).
              </div>
            ) : (
              <div className="space-y-2.5">
                {result.rca_candidates.map((c) => {
                  const hasLineageTarget = Boolean(c.relation && c.column);
                  const lineageHref = hasLineageTarget
                    ? `/lineage?relation=${encodeURIComponent(c.relation as string)}&column=${encodeURIComponent(c.column as string)}`
                    : null;
                  return (
                    <div
                      key={c.candidate_id}
                      className="p-3 rounded-md border border-slate-800 bg-slate-900/50 text-xs space-y-1.5"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-mono text-emerald-300 font-medium">{c.candidate_id}</span>
                          <span className="text-slate-100 font-medium">{c.title}</span>
                          <span className="px-1.5 py-0.5 rounded bg-slate-800 text-slate-300 text-[10px]">
                            {c.fault_origin}
                          </span>
                        </div>
                        <span className="font-mono text-slate-300">
                          score={c.score.toFixed(2)} · {c.confidence}
                        </span>
                      </div>
                      <div className="text-slate-300">{c.rationale}</div>
                      <div className="text-slate-400">Lineage: {c.lineage_summary}</div>
                      <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                        <div className="text-[11px] text-slate-500">
                          Supporting: {c.supporting_evidence_ids.length} · Contradicting:{" "}
                          {c.contradicting_evidence_ids.length}
                        </div>
                        {lineageHref && (
                          <Link
                            href={lineageHref}
                            className="inline-flex items-center gap-1 px-2.5 py-1 rounded border border-emerald-700/70 bg-emerald-950/30 hover:bg-emerald-900/40 text-emerald-300 font-medium"
                          >
                            Explore in Lineage <ExternalLink className="w-3 h-3" />
                          </Link>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}

            {result.affected_models.length > 0 && (
              <div className="text-xs text-slate-400">
                Affected models:{" "}
                <span className="font-mono text-slate-300">{result.affected_models.join(", ")}</span>
              </div>
            )}
          </section>

          {/* Warnings & Deferred */}
          {(result.warnings.length > 0 || result.unsupported_or_deferred.length > 0) && (
            <section className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
              <div className="p-4 rounded-lg border border-slate-800 bg-[#0d1322] space-y-2">
                <div className="font-medium text-slate-200">Warnings</div>
                {result.warnings.length === 0 ? (
                  <div className="text-slate-500">None.</div>
                ) : (
                  <ul className="list-disc pl-4 text-amber-300/90 space-y-1">
                    {result.warnings.map((w, i) => (
                      <li key={i}>{w}</li>
                    ))}
                  </ul>
                )}
              </div>
              <div className="p-4 rounded-lg border border-slate-800 bg-[#0d1322] space-y-2">
                <div className="font-medium text-slate-200">Deferred / Unsupported Checks</div>
                <ul className="list-disc pl-4 text-slate-400 space-y-1">
                  {result.unsupported_or_deferred.map((u, i) => (
                    <li key={i}>{u}</li>
                  ))}
                </ul>
              </div>
            </section>
          )}
        </div>
      )}
    </div>
  );
}

export default function InteractiveLabPage() {
  return (
    <Suspense fallback={<div className="text-sm text-slate-400">Loading Interactive Lab...</div>}>
      <InteractiveLabContent />
    </Suspense>
  );
}

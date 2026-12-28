const DQ_GROUPS = [
  { id: "GROUP_1_COLUMN_NULL_RATES", desc: "SQL NULL vs. blank strings; preserves 243,007 raw / 235,151 canonical Customer ID NULLs." },
  { id: "GROUP_2_EXACT_AND_OVERLAP_DUPLICATES", desc: "Cross-sheet Dec overlap (22,523), authority dedup (11,812 removed), 0 canonical residual." },
  { id: "GROUP_3_REPEATED_INVOICE_STOCKCODE", desc: "Primary original (11,162 pairs / 11,612 extra) & normalized diagnostic (11,165 / 11,615)." },
  { id: "GROUP_4_INVALID_QUANTITY", desc: "Zero/non-integral checks, 17,913 CANCELLATION_RETURN, 3,393 INVENTORY_ADJUSTMENT." },
  { id: "GROUP_5_INVALID_PRICE", desc: "Exact Decimal parseability, zero (6,202 raw), negative (5), 3-decimal (18)." },
  { id: "GROUP_6_INVALID_DATE_AND_ID_FORMATS", desc: "InvoiceDate validity, 824,364 5-digit Customer IDs, 174 StockCode collisions." },
  { id: "GROUP_7_SCHEMA_AND_INVOICE_CONSISTENCY", desc: "Exact 8-column source contract, 0 invoice consistency violations, 13 multi-country customers." },
  { id: "GROUP_8_VOLUME_AND_MISSING_BATCH", desc: "1,067,371 raw → 1,033,036 canonical (0 residual), 739-day calendar (604 active / 135 closed)." },
  { id: "GROUP_9_SIMULATED_FRESHNESS", desc: "DEFERRED when arrival SLA timestamps are absent (evaluated on replay metadata when provided)." },
];

const VERIFICATION_MATRIX = [
  { capability: "Phase 11 Deterministic DQ Engine", scope: "OFFLINE EVALUATION", status: "Verified on clean baseline & faulted fixtures" },
  { capability: "Phase 12 Statistical Monitors (M1–M5)", scope: "OFFLINE EVALUATION", status: "Causal monitoring (PSI, Median/MAD + IQR, two-proportion z-test); 137-day backtest, 959 checks, 65 flagged (0.0678)" },
  { capability: "Phase 13 SQLGlot Lineage & Blast Radius", scope: "LIVE DEMO / OFFLINE", status: "Loads actual analytics/dbt/models/*.sql (9 models) without DB execution" },
  { capability: "Phase 14 Deterministic RCA", scope: "LIVE DEMO / OFFLINE", status: "Authoritative heuristic ranking over Phases 11–13 evidence" },
  { capability: "Interactive Lab (F01, F06, F08, F10, F13, C02)", scope: "PUBLIC DEMO (FLAG-GATED)", status: "264-row synthetic fixture; requires PUBLIC_DEMO_MODE + PUBLIC_INTERACTIVE_LAB_ENABLED" },
  { capability: "Stateless SQL Patch Validator", scope: "LIVE VALIDATION (FLAG-GATED)", status: "SQLGlot AST + destructive/masking blocking; zero SQL execution or file writes" },
  { capability: "Phase 16 Gemini API & PostgresSaver", scope: "UNVERIFIED LIVE", status: "Tested offline with DeterministicFakeAssistant & MemorySaver" },
  { capability: "Phase 17 Neon Branch Verify & GitHub PR", scope: "OFFLINE-TESTED / LIVE UNVERIFIED", status: "PostgresDbtWorkloadExecutor implemented & bound fail-closed; flags False; mocked HTTP & stubbed subprocess tests pass (16/16)" },
  { capability: "Mode B OIDC / RBAC on Private Remediation API", scope: "IMPLEMENTED (NO LOGIN UI)", status: "11 /api/v1/remediation/* routes protected by RS256 OIDC + RBAC + SoD; frontend OIDC login UI explicitly deferred" },
];

const TEST_EVIDENCE = [
  {
    suite: "General Analytics & Pipeline Suite (tests/)",
    result: "216 passed, 0 failed (410.70s, exit 0)",
    source: "tests/ (37 files — Phases 4–18 + regressions)",
  },
  {
    suite: "Full Backend Suite (backend/tests/)",
    result: "42 passed, 0 failed (111.81s, exit 0)",
    source: "backend/tests/ (7 files — API, lab, CORS, config, Phase 17)",
  },
  {
    suite: "Phase 17 API & Workload Executor",
    result: "16 passed, 0 failed (51.65s, exit 0)",
    source: "test_phase17_remediation_api.py + test_phase17_workload_executor.py",
  },
  {
    suite: "Interactive Lab (Deterministic Clock)",
    result: "15 passed, 0 failed (17.58s, exit 0)",
    source: "backend/tests/test_interactive_lab.py",
  },
  {
    suite: "Alembic Migration Cycle (disposable SQLite)",
    result: "0001 → 0002 → 0003 (exit 0)",
    source: "Local SQLite verified; PostgreSQL 16 verification pending CI push",
  },
  {
    suite: "Classification Seed Drift Check",
    result: "CHECK_PASSED: no drift",
    source: "analytics/dbt/generate_classification_seeds.py --check",
  },
];

export default function EvaluationPage() {
  return (
    <div className="space-y-6 max-w-6xl">
      <div>
        <h1 className="text-2xl font-semibold text-slate-100">Evaluation &amp; Verification Evidence</h1>
        <p className="text-sm text-slate-400">
          Traceable summary of verified offline benchmarks, DQ baseline counts, fault catalogue, and
          Real vs. Mocked vs. Deferred status. Every metric is traced to repository artifacts.
        </p>
      </div>

      {/* Headline Verified Facts */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3 text-xs">
        <MetricBox label="Raw / Canonical Rows" value="1,067,371 / 1,033,036" note="docs/data_quality_baseline.md" />
        <MetricBox label="Phase 8 Baseline Table" value="66 rows" note="52 MATCH · 13 INFO · 1 DEFERRED" />
        <MetricBox label="Phase 9 Catalogue" value="14 Faults · 5 Controls" note="F01–F14, C01–C05 (6 in /lab)" />
        <MetricBox label="Phase 12 Backtest Flag Rate" value="0.0678 (65 / 959)" note="137 comparable evaluation days" />
      </div>

      {/* Real vs Mocked vs Deferred Matrix */}
      <section className="p-4 rounded-lg border border-slate-800 bg-[#0d1322] space-y-3">
        <h2 className="text-base font-medium text-slate-100">Capability Status: Live vs. Offline vs. Deferred</h2>
        <div className="overflow-x-auto">
          <table className="w-full text-xs text-left min-w-[640px]">
            <thead className="text-slate-400 border-b border-slate-800 uppercase text-[11px]">
              <tr>
                <th className="py-2 pr-3">Capability</th>
                <th className="py-2 pr-3">Scope</th>
                <th className="py-2">Verified Evidence / Notes</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/60">
              {VERIFICATION_MATRIX.map((row) => (
                <tr key={row.capability}>
                  <td className="py-2 pr-3 text-slate-200 font-medium">{row.capability}</td>
                  <td className="py-2 pr-3">
                    <span className="px-1.5 py-0.5 rounded bg-slate-800 border border-slate-700 text-[10px] text-slate-300 font-mono">
                      {row.scope}
                    </span>
                  </td>
                  <td className="py-2 text-slate-400">{row.status}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {/* Nine Approved DQ Metric Groups */}
      <section className="p-4 rounded-lg border border-slate-800 bg-[#0d1322] space-y-3">
        <h2 className="text-base font-medium text-slate-100">
          Nine Approved DQ Metric Groups (docs/deterministic_dq_engine.md)
        </h2>
        <div className="overflow-x-auto">
          <table className="w-full text-xs text-left min-w-[560px]">
            <thead className="text-slate-400 border-b border-slate-800 uppercase text-[11px]">
              <tr>
                <th className="py-2 pr-3">Metric Group</th>
                <th className="py-2">Verified Baseline Behavior</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/60">
              {DQ_GROUPS.map((g) => (
                <tr key={g.id}>
                  <td className="py-2 pr-3 font-mono text-emerald-300 whitespace-nowrap">{g.id}</td>
                  <td className="py-2 text-slate-300">{g.desc}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {/* Test & Verification Runs */}
      <section className="p-4 rounded-lg border border-slate-800 bg-[#0d1322] space-y-3">
        <h2 className="text-base font-medium text-slate-100">Recorded Automated Test Evidence</h2>
        <div className="overflow-x-auto">
          <table className="w-full text-xs text-left min-w-[600px]">
            <thead className="text-slate-400 border-b border-slate-800 uppercase text-[11px]">
              <tr>
                <th className="py-2 pr-3">Suite</th>
                <th className="py-2 pr-3">Result</th>
                <th className="py-2">Scope / Reference</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/60">
              {TEST_EVIDENCE.map((t) => (
                <tr key={t.suite}>
                  <td className="py-2 pr-3 text-slate-200 font-medium">{t.suite}</td>
                  <td className="py-2 pr-3 font-mono text-emerald-300">{t.result}</td>
                  <td className="py-2 text-slate-400">{t.source}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="text-[11px] text-slate-500">
          Note: DriftMedic&apos;s Phase 12 monitors are causal statistical detectors (PSI, Median/MAD + IQR
          fallback, two-proportion z-test) — not black-box ML models. No fabricated accuracy, precision,
          or F1 claims are made.
        </p>
      </section>
    </div>
  );
}

function MetricBox({ label, value, note }: { label: string; value: string; note: string }) {
  return (
    <div className="p-3.5 rounded-lg border border-slate-800 bg-[#0d1322] space-y-1">
      <div className="text-slate-400">{label}</div>
      <div className="text-base font-semibold text-slate-100 font-mono">{value}</div>
      <div className="text-[10px] text-slate-500">{note}</div>
    </div>
  );
}

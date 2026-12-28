export interface DashboardSummary {
  total_incidents: number;
  by_status: Record<string, number>;
  by_severity: Record<string, number>;
  total_analyses: number;
  total_investigations: number;
  active_investigations: number;
  public_demo_mode?: boolean;
}

export interface Incident {
  id: string;
  external_id: string | null;
  title: string;
  description: string;
  source_pipeline: string;
  severity: "CRITICAL" | "HIGH" | "MEDIUM" | "LOW";
  priority: number;
  status: string;
  first_observed_at: string | null;
  last_observed_at: string | null;
  created_at: string;
  updated_at: string;
  resolved_at: string | null;
  closed_at: string | null;
}

export interface IncidentListResponse {
  items: Incident[];
  total: number;
  offset: number;
  limit: number;
}

export interface EvidenceItem {
  id: string;
  incident_id: string;
  evidence_key: string;
  evidence_source: string;
  evidence_type: string;
  reference_id: string;
  relation_name: string | null;
  column_name: string | null;
  payload: Record<string, unknown>;
  provenance: Record<string, unknown>;
  recorded_at: string;
}

export interface RCACandidate {
  candidate_id: string;
  title: string;
  fault_origin: string;
  relation: string | null;
  column: string | null;
  supporting_evidence_ids: string[];
  contradicting_evidence_ids: string[];
  lineage_summary: string;
  score: number;
  score_components: Record<string, number>;
  confidence: string;
  rationale: string;
  limitations: string[];
}

export interface RCAReportJson {
  analysis_status?: string;
  source_vs_transformation?: string;
  overall_confidence?: string;
  summary?: string;
  ranked_candidates?: RCACandidate[];
  affected_models?: string[];
  affected_columns?: string[];
  diagnostics_and_limitations?: string[];
}

export interface AnalysisRecord {
  id: string;
  incident_id: string;
  version: number;
  engine_version: string;
  analysis_status: string;
  leading_candidate_id: string | null;
  source_vs_transformation: string;
  confidence_category: string;
  report_json: RCAReportJson;
  evidence_ids: string[];
  created_at: string;
}

export interface EventRecord {
  id: number;
  incident_id: string;
  event_type: string;
  previous_status: string | null;
  new_status: string | null;
  actor: string;
  event_metadata: Record<string, unknown>;
  recorded_at: string;
}

export interface InvestigationRecord {
  id: string;
  incident_id: string;
  thread_id: string;
  status: string;
  analysis_id: string | null;
  leading_candidate_id: string | null;
  narrative: string;
  cited_evidence_ids: string[];
  invalid_citations: string[];
  unresolved_questions: string[];
  tool_calls: Array<{
    tool_name: string;
    status: string;
    result_summary: string;
    error_message?: string | null;
  }>;
  iteration_count: number;
  checkpoint_backend: string;
  error_message: string | null;
  created_at: string;
  completed_at: string | null;
}

export interface LineageGraphResponse {
  nodes: Array<{
    id: string;
    name: string;
    node_type: string;
    layer?: string;
    schema: string;
    column_count: number;
  }>;
  edges: Array<{
    id: string;
    source: string;
    target: string;
    edge_type: string;
  }>;
  column_node_count: number;
  column_edge_count: number;
}

export interface BlastRadiusResponse {
  source_relation: string;
  source_column: string;
  source_col_id: string;
  found_in_graph: boolean;
  directly_affected_columns: string[];
  transitively_affected_columns: string[];
  affected_models: string[];
  dependency_paths: string[][];
  unresolved_limitations: string[];
  distinct_affected_model_count: number;
  distinct_affected_column_count: number;
}

/* ── Stage 1 Interactive Lab Contracts (backend/app/schemas/demo.py) ── */

export interface DemoScenarioInfo {
  scenario_id: string;
  name: string;
  short_description: string;
  category: string;
  scenario_type: "FAULT" | "CONTROL";
  injection_layer: string;
  remediation_mode: string;
  analytical_areas: string[];
  availability_status: "AVAILABLE";
}

export interface DemoRuleFinding {
  rule_id: string;
  metric_group: string;
  rule_name: string;
  status: string;
  severity: string;
  observed_value: unknown;
  expected_value: unknown;
  comparison_operator: string;
  explanation: string;
}

export interface DemoMonitorFinding {
  monitor_id: string;
  monitor_name: string;
  metric_name: string;
  status: string;
  observed_value: unknown;
  baseline_value: unknown;
  deviation: unknown;
  score: unknown;
  score_type: string;
  threshold: unknown;
  sample_size: number;
  min_required_sample_size: number;
  explanation?: string | null;
}

export interface DemoRCACandidate {
  candidate_id: string;
  title: string;
  fault_origin: string;
  score: number;
  confidence: string;
  relation: string | null;
  column: string | null;
  supporting_evidence_ids: string[];
  contradicting_evidence_ids: string[];
  lineage_summary: string;
  rationale: string;
}

export interface DemoMetricsSnapshot {
  total_rows: number;
  valid_sale_rows: number;
  customer_id_null_count: number;
  customer_id_null_rate: number | null;
  record_class_counts: Record<string, number>;
  kpis: Record<string, unknown> | null;
}

export interface DemoDataProvenance {
  source_kind: string;
  fixture_name: string;
  fixture_sha256: string;
  baseline_row_count: number;
  contains_real_customer_data: boolean;
  production_detection: boolean;
}

export interface DemoLineageLink {
  relation: string;
  column: string;
  href: string;
}

export interface DemoRunResult {
  run_id: string;
  scenario_id: string;
  scenario_name: string;
  scenario_type: "FAULT" | "CONTROL";
  injection_layer: string;
  execution_status: "COMPLETED" | "FAILED";
  started_at_utc: string;
  completed_at_utc: string;
  duration_ms: number;
  data_provenance: DemoDataProvenance;
  baseline_metrics: DemoMetricsSnapshot;
  observed_metrics: DemoMetricsSnapshot;
  dq_overall_status: string;
  dq_rules: DemoRuleFinding[];
  statistical_monitors: DemoMonitorFinding[];
  rca_status: string;
  rca_summary: string;
  rca_source_vs_transformation: string;
  rca_candidates: DemoRCACandidate[];
  affected_models: string[];
  affected_columns: string[];
  lineage_links: DemoLineageLink[];
  warnings: string[];
  unsupported_or_deferred: string[];
  ephemeral_cache_notice: string;
}

export interface DemoPatchValidateRequest {
  relative_path: string;
  proposed_content: string;
}

export interface DemoPatchValidateResponse {
  valid: boolean;
  relative_path: string;
  patch_hash: string | null;
  risk_level: string;
  unified_diff: string;
  destructive_findings: string[];
  masking_warnings: string[];
  errors: string[];
  sql_executed: boolean;
  filesystem_modified: boolean;
  notice: string;
}

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

const API_BASE = (process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8000/api/v1").replace(/\/+$/, "");
const BACKEND_ORIGIN = API_BASE.replace(/\/api\/v1$/i, "");

function mintCorrelationId(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return `ui-${crypto.randomUUID()}`;
  }
  return `ui-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
}

function parseErrorMessage(raw: string, fallback: string): string {
  const trimmed = raw.trim();
  if (!trimmed) return fallback;
  try {
    const parsed = JSON.parse(trimmed) as { detail?: unknown };
    if (typeof parsed.detail === "string" && parsed.detail.trim()) {
      return parsed.detail;
    }
  } catch {
    // plain text error body
  }
  return trimmed;
}

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const controller = new AbortController();
  const externalSignal = init?.signal;
  const onExternalAbort = () => controller.abort();
  if (externalSignal) {
    if (externalSignal.aborted) {
      controller.abort();
    } else {
      externalSignal.addEventListener("abort", onExternalAbort, { once: true });
    }
  }
  const timeout = setTimeout(() => controller.abort("timeout"), 90000);
  try {
    const res = await fetch(`${API_BASE}${path}`, {
      ...init,
      signal: controller.signal,
      headers: {
        "Content-Type": "application/json",
        "X-Correlation-ID": mintCorrelationId(),
        ...(init?.headers ?? {}),
      },
      cache: "no-store",
    });
    if (!res.ok) {
      const text = await res.text().catch(() => res.statusText);
      throw new ApiError(res.status, parseErrorMessage(text, `HTTP ${res.status}`));
    }
    return (await res.json()) as T;
  } catch (err) {
    if (err instanceof Error && err.name === "AbortError") {
      if (externalSignal?.aborted) {
        throw err;
      }
      throw new ApiError(
        504,
        "Request timed out after 90s. Free-tier Render backends can take ~1 minute to wake after inactivity.",
      );
    }
    throw err;
  } finally {
    clearTimeout(timeout);
    if (externalSignal) {
      externalSignal.removeEventListener("abort", onExternalAbort);
    }
  }
}

export const driftmedicApi = {
  checkHealthLive: async (signal?: AbortSignal): Promise<{ status: string }> => {
    const res = await fetch(`${BACKEND_ORIGIN}/health/live`, {
      signal,
      cache: "no-store",
    });
    if (!res.ok) {
      throw new ApiError(res.status, `Health check failed (HTTP ${res.status})`);
    }
    return (await res.json()) as { status: string };
  },
  getDashboardSummary: () => apiFetch<DashboardSummary>("/dashboard/summary"),
  listIncidents: (params?: { status?: string; severity?: string; limit?: number; offset?: number }) => {
    const q = new URLSearchParams();
    if (params?.status) q.set("status", params.status);
    if (params?.severity) q.set("severity", params.severity);
    q.set("limit", String(params?.limit ?? 20));
    q.set("offset", String(params?.offset ?? 0));
    return apiFetch<IncidentListResponse>(`/incidents?${q.toString()}`);
  },
  getIncident: (id: string) => apiFetch<Incident>(`/incidents/${encodeURIComponent(id)}`),
  listEvidence: (id: string) => apiFetch<EvidenceItem[]>(`/incidents/${encodeURIComponent(id)}/evidence`),
  listAnalyses: (id: string) => apiFetch<AnalysisRecord[]>(`/incidents/${encodeURIComponent(id)}/analyses`),
  listEvents: (id: string) => apiFetch<EventRecord[]>(`/incidents/${encodeURIComponent(id)}/events`),
  listInvestigations: (id: string) =>
    apiFetch<InvestigationRecord[]>(`/incidents/${encodeURIComponent(id)}/investigations`),
  launchInvestigation: (id: string, includeDbtLineage = true) =>
    apiFetch<InvestigationRecord>(`/incidents/${encodeURIComponent(id)}/investigate`, {
      method: "POST",
      body: JSON.stringify({ include_dbt_lineage: includeDbtLineage, actor: "workbench_ui" }),
    }),
  getLineageGraph: () => apiFetch<LineageGraphResponse>("/lineage/graph"),
  getBlastRadius: (relation: string, column: string) => {
    const q = new URLSearchParams({ relation, column });
    return apiFetch<BlastRadiusResponse>(`/lineage/blast-radius?${q.toString()}`);
  },
  listDemoScenarios: (signal?: AbortSignal) =>
    apiFetch<DemoScenarioInfo[]>("/demo/scenarios", { signal }),
  runDemoScenario: (scenarioId: string, signal?: AbortSignal) =>
    apiFetch<DemoRunResult>("/demo/runs", {
      method: "POST",
      body: JSON.stringify({ scenario_id: scenarioId }),
      signal,
    }),
  getDemoRun: (runId: string, signal?: AbortSignal) =>
    apiFetch<DemoRunResult>(`/demo/runs/${encodeURIComponent(runId)}`, { signal }),
  validateDemoPatch: (payload: DemoPatchValidateRequest, signal?: AbortSignal) =>
    apiFetch<DemoPatchValidateResponse>("/demo/validate-patch", {
      method: "POST",
      body: JSON.stringify(payload),
      signal,
    }),
};

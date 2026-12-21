export interface DashboardSummary {
  total_incidents: number;
  by_status: Record<string, number>;
  by_severity: Record<string, number>;
  total_analyses: number;
  total_investigations: number;
  active_investigations: number;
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

export interface AnalysisRecord {
  id: string;
  incident_id: string;
  version: number;
  engine_version: string;
  analysis_status: string;
  leading_candidate_id: string | null;
  source_vs_transformation: string;
  confidence_category: string;
  report_json: Record<string, unknown>;
  evidence_ids: string[];
  created_at: string;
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

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8000/api/v1";

function mintCorrelationId(): string {
  return `ui-${Math.random().toString(36).slice(2, 12)}`;
}

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 15000);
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
      throw new ApiError(res.status, text || `HTTP ${res.status}`);
    }
    return (await res.json()) as T;
  } finally {
    clearTimeout(timeout);
  }
}

export const driftmedicApi = {
  getDashboardSummary: () => apiFetch<DashboardSummary>("/dashboard/summary"),
  listIncidents: (params?: { status?: string; severity?: string; limit?: number; offset?: number }) => {
    const q = new URLSearchParams();
    if (params?.status) q.set("status", params.status);
    if (params?.severity) q.set("severity", params.severity);
    q.set("limit", String(params?.limit ?? 50));
    q.set("offset", String(params?.offset ?? 0));
    return apiFetch<IncidentListResponse>(`/incidents?${q.toString()}`);
  },
  getIncident: (id: string) => apiFetch<Incident>(`/incidents/${encodeURIComponent(id)}`),
  listEvidence: (id: string) => apiFetch<EvidenceItem[]>(`/incidents/${encodeURIComponent(id)}/evidence`),
  listAnalyses: (id: string) => apiFetch<AnalysisRecord[]>(`/incidents/${encodeURIComponent(id)}/analyses`),
  listInvestigations: (id: string) =>
    apiFetch<InvestigationRecord[]>(`/incidents/${encodeURIComponent(id)}/investigations`),
  launchInvestigation: (id: string, includeDbtLineage = true) =>
    apiFetch<InvestigationRecord>(`/incidents/${encodeURIComponent(id)}/investigate`, {
      method: "POST",
      body: JSON.stringify({ include_dbt_lineage: includeDbtLineage, actor: "workbench_ui" }),
    }),
  getLineageGraph: () => apiFetch<LineageGraphResponse>("/lineage/graph"),
};

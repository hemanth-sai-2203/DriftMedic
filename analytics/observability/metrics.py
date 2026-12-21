"""Low-cardinality Prometheus-compatible operational metrics for DriftMedic."""

from __future__ import annotations

from prometheus_client import CollectorRegistry, Counter, Histogram, generate_latest


class DriftMedicMetrics:
    """Isolated Prometheus registry avoiding high-cardinality labels."""

    def __init__(self, registry: CollectorRegistry | None = None) -> None:
        self.registry = registry or CollectorRegistry()

        # API metrics
        self.api_requests_total = Counter(
            "driftmedic_api_requests_total",
            "Total HTTP requests handled by FastAPI.",
            labelnames=("method", "route", "status_code"),
            registry=self.registry,
        )
        self.api_request_duration_seconds = Histogram(
            "driftmedic_api_request_duration_seconds",
            "HTTP request latency in seconds.",
            labelnames=("method", "route"),
            registry=self.registry,
        )

        # Incidents & RCA
        self.incidents_created_total = Counter(
            "driftmedic_incidents_created_total",
            "Total incidents created.",
            labelnames=("severity",),
            registry=self.registry,
        )
        self.incident_transitions_total = Counter(
            "driftmedic_incident_transitions_total",
            "Total incident lifecycle transitions.",
            labelnames=("target_status",),
            registry=self.registry,
        )
        self.rca_executions_total = Counter(
            "driftmedic_rca_executions_total",
            "Total deterministic Phase 14 RCA runs.",
            labelnames=("status",),
            registry=self.registry,
        )

        # Agentic investigations
        self.investigations_total = Counter(
            "driftmedic_investigations_total",
            "Total Phase 16 LangGraph investigations.",
            labelnames=("status",),
            registry=self.registry,
        )
        self.investigation_tool_calls_total = Counter(
            "driftmedic_investigation_tool_calls_total",
            "Total allowlisted MCP/investigation tool invocations.",
            labelnames=("tool_name", "status"),
            registry=self.registry,
        )
        self.gemini_failures_total = Counter(
            "driftmedic_gemini_failures_total",
            "Total Gemini assistant call failures.",
            registry=self.registry,
        )

        # Remediation & Safety
        self.remediation_verdicts_total = Counter(
            "driftmedic_remediation_verdicts_total",
            "Branch verification verdict distribution.",
            labelnames=("verdict",),
            registry=self.registry,
        )
        self.remediation_approvals_total = Counter(
            "driftmedic_remediation_approvals_total",
            "Explicit remediation approval decisions.",
            labelnames=("decision",),
            registry=self.registry,
        )
        self.safety_blocks_total = Counter(
            "driftmedic_safety_blocks_total",
            "Blocked unauthorized, SoD, hash-mismatch, or production-target actions.",
            labelnames=("reason",),
            registry=self.registry,
        )

    def render_prometheus(self) -> bytes:
        return generate_latest(self.registry)


DEFAULT_METRICS = DriftMedicMetrics()

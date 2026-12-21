"""Official Python MCP SDK server with Streamable HTTP transport.

Exposes validated, read-only / deterministic DriftMedic investigation tools
backed by Phase 11-15 implementations. Never exposes unsafe SQL/dbt execution,
branch creation, or remediation patching.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from sqlalchemy.orm import Session

from analytics.investigation.tool_registry import InvestigationToolkit


def create_mcp_server(
    *,
    db_session_factory: Callable[[], Session] | None = None,
    dbt_project_dir: str | Path = "analytics/dbt",
    host: str = "127.0.0.1",
    port: int = 8001,
    name: str = "DriftMedic Investigation MCP",
):
    """Build a FastMCP server configured for Streamable HTTP transport."""
    from mcp.server.mcpserver import MCPServer

    if db_session_factory is None:
        from backend.app.core.database import SessionLocal

        db_session_factory = SessionLocal

    toolkit = InvestigationToolkit(
        db_session_factory=db_session_factory,
        dbt_project_dir=dbt_project_dir,
    )
    server = MCPServer(name)

    @server.tool(name="get_incident", description="Retrieve an incident by ID.")
    def get_incident(incident_id: str) -> dict[str, Any]:
        return toolkit.get_incident(incident_id)

    @server.tool(
        name="list_incident_evidence",
        description="List all persisted evidence items attached to an incident.",
    )
    def list_incident_evidence(incident_id: str) -> list[dict[str, Any]]:
        return toolkit.list_incident_evidence(incident_id)

    @server.tool(
        name="list_incident_analyses",
        description="List versioned deterministic RCA analyses for an incident.",
    )
    def list_incident_analyses(incident_id: str) -> list[dict[str, Any]]:
        return toolkit.list_incident_analyses(incident_id)

    @server.tool(
        name="get_analysis_report",
        description="Retrieve a specific deterministic RCA analysis report.",
    )
    def get_analysis_report(incident_id: str, analysis_id: str) -> dict[str, Any]:
        return toolkit.get_analysis_report(incident_id, analysis_id)

    @server.tool(
        name="build_dbt_lineage_summary",
        description="Parse the local dbt project with SQLGlot and return a lineage summary.",
    )
    def build_dbt_lineage_summary() -> dict[str, Any]:
        return toolkit.build_dbt_lineage_summary()

    @server.tool(
        name="calculate_column_blast_radius",
        description="Compute downstream column/model blast radius for a dbt relation column.",
    )
    def calculate_column_blast_radius(relation_name: str, column_name: str) -> dict[str, Any]:
        return toolkit.calculate_column_blast_radius(relation_name, column_name)

    @server.tool(
        name="run_deterministic_rca",
        description="Execute authoritative Phase 14 deterministic RCA via the backend service.",
    )
    def run_deterministic_rca(
        incident_id: str,
        include_dbt_lineage: bool = True,
        actor: str = "mcp_client",
    ) -> dict[str, Any]:
        return toolkit.run_deterministic_rca(
            incident_id,
            include_dbt_lineage=include_dbt_lineage,
            actor=actor,
        )

    return server

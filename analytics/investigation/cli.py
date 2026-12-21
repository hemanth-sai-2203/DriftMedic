"""CLI for DriftMedic Official Phase 16 MCP server and offline investigation."""

from __future__ import annotations

import argparse
import json

from analytics.investigation.config import get_investigation_config
from analytics.investigation.mcp_server import create_mcp_server


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="DriftMedic Investigation MCP & Workflow CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    serve = sub.add_parser("serve-mcp", help="Run the Streamable HTTP MCP server.")
    serve.add_argument("--host", default=None)
    serve.add_argument("--port", type=int, default=None)

    inv = sub.add_parser("investigate", help="Run a bounded investigation for an incident ID.")
    inv.add_argument("incident_id")
    inv.add_argument("--no-lineage", action="store_true")
    inv.add_argument("--actor", default="investigation_cli")

    args = parser.parse_args(argv)
    cfg = get_investigation_config()

    if args.command == "serve-mcp":
        server = create_mcp_server(
            dbt_project_dir=cfg.dbt_project_dir,
            host=args.host or cfg.mcp_server_host,
            port=args.port or cfg.mcp_server_port,
        )
        server.run(transport="streamable-http")
        return 0

    if args.command == "investigate":
        from analytics.investigation.tool_registry import InvestigationToolkit
        from analytics.investigation.workflow import run_investigation
        from backend.app.core.database import SessionLocal

        toolkit = InvestigationToolkit(SessionLocal, dbt_project_dir=cfg.dbt_project_dir)
        result = run_investigation(
            incident_id=args.incident_id,
            toolkit=toolkit,
            config=cfg,
            include_dbt_lineage=not args.no_lineage,
            actor=args.actor,
        )
        print(json.dumps(result.to_dict(), indent=2))
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())

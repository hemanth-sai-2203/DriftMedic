"""Environment-driven configuration for MCP, Gemini, and LangGraph investigation."""

from __future__ import annotations

import os
from dataclasses import dataclass, field


@dataclass(frozen=True)
class InvestigationConfig:
    gemini_api_key: str = field(default_factory=lambda: os.environ.get("GEMINI_API_KEY", ""))
    gemini_model: str = field(
        default_factory=lambda: os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
    )
    gemini_timeout_seconds: float = field(
        default_factory=lambda: float(os.environ.get("GEMINI_TIMEOUT_SECONDS", "30"))
    )
    gemini_max_retries: int = field(
        default_factory=lambda: int(os.environ.get("GEMINI_MAX_RETRIES", "2"))
    )
    gemini_max_output_tokens: int = field(
        default_factory=lambda: int(os.environ.get("GEMINI_MAX_OUTPUT_TOKENS", "1024"))
    )

    mcp_server_host: str = field(
        default_factory=lambda: os.environ.get("MCP_SERVER_HOST", "127.0.0.1")
    )
    mcp_server_port: int = field(
        default_factory=lambda: int(os.environ.get("MCP_SERVER_PORT", "8001"))
    )
    mcp_server_url: str = field(
        default_factory=lambda: os.environ.get("MCP_SERVER_URL", "http://127.0.0.1:8001/mcp")
    )

    checkpoint_database_url: str = field(
        default_factory=lambda: os.environ.get("LANGGRAPH_CHECKPOINT_DATABASE_URL", "")
    )
    dbt_project_dir: str = field(
        default_factory=lambda: os.environ.get("DRIFTMEDIC_DBT_DIR", "analytics/dbt")
    )

    max_iterations: int = field(
        default_factory=lambda: int(os.environ.get("INVESTIGATION_MAX_ITERATIONS", "10"))
    )
    max_tool_calls: int = field(
        default_factory=lambda: int(os.environ.get("INVESTIGATION_MAX_TOOL_CALLS", "12"))
    )
    max_duration_seconds: float = field(
        default_factory=lambda: float(os.environ.get("INVESTIGATION_MAX_DURATION_SECONDS", "60"))
    )

    def has_gemini_key(self) -> bool:
        return bool(self.gemini_api_key.strip())


def get_investigation_config() -> InvestigationConfig:
    return InvestigationConfig()

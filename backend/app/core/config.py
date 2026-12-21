"""Environment-driven backend configuration (zero hardcoded credentials)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Settings:
    app_name: str = "DriftMedic Incident Management API"
    app_version: str = "1.0.0"
    api_prefix: str = "/api/v1"
    app_env: str = field(default_factory=lambda: os.environ.get("APP_ENV", "development"))
    database_url: str = field(
        default_factory=lambda: os.environ.get("DATABASE_URL", "sqlite:///./driftmedic_local.db")
    )
    cors_allowed_origins: tuple[str, ...] = field(
        default_factory=lambda: tuple(
            o.strip()
            for o in os.environ.get("CORS_ALLOWED_ORIGINS", "").split(",")
            if o.strip()
        )
    )
    dbt_project_dir: str = field(
        default_factory=lambda: os.environ.get("DRIFTMEDIC_DBT_DIR", "analytics/dbt")
    )
    public_demo_mode: bool = field(
        default_factory=lambda: os.environ.get("PUBLIC_DEMO_MODE", "false").strip().lower()
        in ("1", "true", "yes", "on")
    )


def get_settings() -> Settings:
    return Settings()

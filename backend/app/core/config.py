"""Environment-driven backend configuration (zero hardcoded credentials)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field


class ConfigurationError(RuntimeError):
    """Raised when required application configuration is missing or invalid."""


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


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
    # Mode A: Public portfolio demo (all live remediation remains disabled)
    public_demo_mode: bool = field(default_factory=lambda: _env_bool("PUBLIC_DEMO_MODE", False))
    public_interactive_lab_enabled: bool = field(
        default_factory=lambda: _env_bool("PUBLIC_INTERACTIVE_LAB_ENABLED", False)
    )

    # Mode B: Private authenticated Phase 17 remediation flags (all disabled by default)
    oidc_auth_enabled: bool = field(default_factory=lambda: _env_bool("OIDC_AUTH_ENABLED", False))
    oidc_issuer: str = field(default_factory=lambda: os.environ.get("OIDC_ISSUER", "").strip())
    oidc_audience: str = field(default_factory=lambda: os.environ.get("OIDC_AUDIENCE", "").strip())
    oidc_jwks_url: str = field(default_factory=lambda: os.environ.get("OIDC_JWKS_URL", "").strip())
    oidc_roles_claim: str = field(
        default_factory=lambda: os.environ.get("OIDC_ROLES_CLAIM", "roles").strip() or "roles"
    )
    remediation_private_api_enabled: bool = field(
        default_factory=lambda: _env_bool("REMEDIATION_PRIVATE_API_ENABLED", False)
    )
    branch_verification_live_enabled: bool = field(
        default_factory=lambda: _env_bool("BRANCH_VERIFICATION_LIVE_ENABLED", False)
    )
    github_pr_live_enabled: bool = field(
        default_factory=lambda: _env_bool("GITHUB_PR_LIVE_ENABLED", False)
    )

    # Explicit non-production remediation target settings (no secrets hardcoded)
    remediation_target_repository: str = field(
        default_factory=lambda: os.environ.get("REMEDIATION_TARGET_REPOSITORY", "").strip()
    )
    remediation_base_branch: str = field(
        default_factory=lambda: os.environ.get("REMEDIATION_BASE_BRANCH", "main").strip() or "main"
    )
    remediation_approved_base_commit: str = field(
        default_factory=lambda: os.environ.get("REMEDIATION_APPROVED_BASE_COMMIT", "").strip()
    )
    neon_project_id: str = field(
        default_factory=lambda: os.environ.get("NEON_PROJECT_ID", "").strip()
    )
    neon_approved_parent_branch_id: str = field(
        default_factory=lambda: os.environ.get("NEON_APPROVED_PARENT_BRANCH_ID", "").strip()
    )
    neon_api_key: str = field(default_factory=lambda: os.environ.get("NEON_API_KEY", "").strip())
    neon_database_name: str = field(
        default_factory=lambda: os.environ.get("NEON_DATABASE_NAME", "driftmedic_dev").strip()
    )
    neon_verification_env: str = field(
        default_factory=lambda: os.environ.get("NEON_VERIFICATION_ENV", "staging").strip()
    )
    github_token: str = field(default_factory=lambda: os.environ.get("GITHUB_TOKEN", "").strip())
    dbt_verify_selectors: tuple[str, ...] = field(
        default_factory=lambda: tuple(
            s.strip()
            for s in os.environ.get(
                "DBT_VERIFY_SELECTORS",
                "stg_online_retail_ii,stg_online_retail_ii__source_audit",
            ).split(",")
            if s.strip()
        )
    )
    dbt_executable: str = field(
        default_factory=lambda: os.environ.get("DBT_EXECUTABLE", "dbt").strip() or "dbt"
    )
    dbt_verify_timeout_seconds: float = field(
        default_factory=lambda: float(os.environ.get("DBT_VERIFY_TIMEOUT_SECONDS", "120"))
    )
    neon_verification_role_name: str = field(
        default_factory=lambda: os.environ.get("NEON_VERIFICATION_ROLE_NAME", "").strip()
    )

    # Observability boundary: in production, unprotected /metrics is disabled unless token set.
    metrics_auth_token: str = field(
        default_factory=lambda: os.environ.get("METRICS_AUTH_TOKEN", "").strip()
    )
    metrics_enabled: bool = field(
        default_factory=lambda: _env_bool(
            "METRICS_ENABLED",
            os.environ.get("APP_ENV", "development").strip().lower() != "production"
            or bool(os.environ.get("METRICS_AUTH_TOKEN", "").strip()),
        )
    )

    def __post_init__(self) -> None:
        # Keep SQLite convenient for local development, but never silently select
        # it for production. Check the raw environment so the implicit default
        # cannot satisfy production's explicit-configuration requirement.
        configured_database_url = os.environ.get("DATABASE_URL", "").strip()
        if self.app_env.strip().lower() == "production" and not configured_database_url:
            raise ConfigurationError(
                "DATABASE_URL must be explicitly configured when APP_ENV=production."
            )
        if self.public_interactive_lab_enabled and not self.public_demo_mode:
            raise ConfigurationError(
                "PUBLIC_INTERACTIVE_LAB_ENABLED requires PUBLIC_DEMO_MODE=true."
            )
        if self.public_demo_mode and self.remediation_private_api_enabled:
            raise ConfigurationError(
                "REMEDIATION_PRIVATE_API_ENABLED cannot be enabled alongside PUBLIC_DEMO_MODE=true."
            )
        if self.remediation_private_api_enabled and not self.oidc_auth_enabled:
            raise ConfigurationError(
                "REMEDIATION_PRIVATE_API_ENABLED requires OIDC_AUTH_ENABLED=true."
            )
        if (
            self.branch_verification_live_enabled
            and not (
                self.neon_project_id
                and self.neon_approved_parent_branch_id
                and self.neon_api_key
            )
        ):
            raise ConfigurationError(
                "BRANCH_VERIFICATION_LIVE_ENABLED requires NEON_PROJECT_ID, "
                "NEON_APPROVED_PARENT_BRANCH_ID, and NEON_API_KEY."
            )
        if self.github_pr_live_enabled and not (
            self.github_token and self.remediation_target_repository
        ):
            raise ConfigurationError(
                "GITHUB_PR_LIVE_ENABLED requires GITHUB_TOKEN and REMEDIATION_TARGET_REPOSITORY."
            )


def get_settings() -> Settings:
    return Settings()

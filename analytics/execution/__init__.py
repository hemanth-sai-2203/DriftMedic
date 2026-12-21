"""DriftMedic Phase 16 (Stages 16.1-16.3) — Offline Mocked Execution Architecture.

Provides provider-agnostic OIDC verification, HMAC-signed append-only audit logs,
Neon disposable child-branch lifecycle guards, and strictly read-only PostgreSQL
and dbt adapter interfaces. Stage 16.4 (live Neon smoke test) is NOT enabled.
"""

from analytics.execution.audit_log import SignedAuditLog
from analytics.execution.auth import (
    AuthenticatedPrincipal,
    AuthError,
    OIDCConfig,
    OIDCVerifier,
    authorize_sod,
)
from analytics.execution.dbt_adapter import DbtReadOnlyAdapter, DbtSafetyError
from analytics.execution.neon_client import (
    NeonBranchClient,
    NeonBranchError,
    NeonBranchRecord,
)
from analytics.execution.postgres_adapter import (
    PostgresSafetyError,
    ReadOnlyPostgresAdapter,
    redact_secrets,
)

__all__ = [
    "AuthError",
    "AuthenticatedPrincipal",
    "DbtReadOnlyAdapter",
    "DbtSafetyError",
    "NeonBranchClient",
    "NeonBranchError",
    "NeonBranchRecord",
    "OIDCConfig",
    "OIDCVerifier",
    "PostgresSafetyError",
    "ReadOnlyPostgresAdapter",
    "SignedAuditLog",
    "authorize_sod",
    "redact_secrets",
]

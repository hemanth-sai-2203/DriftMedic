"""Least-privilege RBAC policy built on top of `analytics.execution.auth`."""

from __future__ import annotations

from enum import Enum

from analytics.execution.auth import AuthError, AuthenticatedPrincipal


class Permission(str, Enum):
    INCIDENT_READ = "incident:read"
    INCIDENT_WRITE = "incident:write"
    EVIDENCE_WRITE = "evidence:write"
    INVESTIGATION_RUN = "investigation:run"
    LINEAGE_READ = "lineage:read"
    RCA_RUN = "rca:run"
    REMEDIATION_READ = "remediation:read"
    REMEDIATION_PROPOSE = "remediation:propose"
    REMEDIATION_VALIDATE = "remediation:validate"
    REMEDIATION_VERIFY = "remediation:verify"
    REMEDIATION_APPROVE = "remediation:approve"
    REMEDIATION_REJECT = "remediation:reject"
    REMEDIATION_HANDOFF = "remediation:handoff"
    PR_HANDOFF = "pr:handoff"
    ADMIN_CONFIG = "admin:config"


ROLE_PERMISSIONS: dict[str, frozenset[Permission]] = {
    "viewer": frozenset(
        {
            Permission.INCIDENT_READ,
            Permission.LINEAGE_READ,
            Permission.REMEDIATION_READ,
        }
    ),
    "analyst": frozenset(
        {
            Permission.INCIDENT_READ,
            Permission.LINEAGE_READ,
            Permission.INVESTIGATION_RUN,
            Permission.RCA_RUN,
            Permission.REMEDIATION_READ,
        }
    ),
    "engineer": frozenset(
        {
            Permission.INCIDENT_READ,
            Permission.INCIDENT_WRITE,
            Permission.EVIDENCE_WRITE,
            Permission.LINEAGE_READ,
            Permission.INVESTIGATION_RUN,
            Permission.RCA_RUN,
            Permission.REMEDIATION_READ,
            Permission.REMEDIATION_PROPOSE,
            Permission.REMEDIATION_VALIDATE,
            Permission.REMEDIATION_VERIFY,
        }
    ),
    "approver": frozenset(
        {
            Permission.INCIDENT_READ,
            Permission.LINEAGE_READ,
            Permission.REMEDIATION_READ,
            Permission.REMEDIATION_APPROVE,
            Permission.REMEDIATION_REJECT,
            Permission.REMEDIATION_HANDOFF,
            Permission.PR_HANDOFF,
        }
    ),
    "admin": frozenset(Permission),
}

MCP_TOOL_PERMISSIONS: dict[str, Permission] = {
    "get_incident": Permission.INCIDENT_READ,
    "list_incident_evidence": Permission.INCIDENT_READ,
    "list_incident_analyses": Permission.INCIDENT_READ,
    "get_analysis_report": Permission.INCIDENT_READ,
    "build_dbt_lineage_summary": Permission.LINEAGE_READ,
    "calculate_column_blast_radius": Permission.LINEAGE_READ,
    "run_deterministic_rca": Permission.RCA_RUN,
}


def effective_permissions(principal: AuthenticatedPrincipal) -> frozenset[Permission]:
    perms: set[Permission] = set()
    for role in principal.roles:
        perms.update(ROLE_PERMISSIONS.get(role.lower(), frozenset()))
    return frozenset(perms)


def authorize_principal(principal: AuthenticatedPrincipal, required: Permission) -> None:
    """Fail closed if the authenticated principal lacks the required permission."""
    perms = effective_permissions(principal)
    if required not in perms:
        raise AuthError(
            f"Principal '{principal.identity_key}' with roles {sorted(principal.roles)} "
            f"lacks required permission '{required.value}'."
        )


def authorize_mcp_tool(principal: AuthenticatedPrincipal, tool_name: str) -> None:
    """Enforce least-privilege permission for an MCP tool invocation."""
    required = MCP_TOOL_PERMISSIONS.get(tool_name)
    if required is None:
        raise AuthError(f"MCP tool '{tool_name}' is not registered in authorization matrix.")
    authorize_principal(principal, required)

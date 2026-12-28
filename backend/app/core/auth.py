"""Fail-closed FastAPI OIDC authentication and RBAC dependencies for Mode B."""

from __future__ import annotations

from functools import lru_cache
from typing import Callable

from fastapi import Depends, Header, HTTPException, status

from analytics.execution.auth import (
    AuthError,
    AuthenticatedPrincipal,
    OIDCConfig,
    OIDCVerifier,
)
from analytics.observability.metrics import DEFAULT_METRICS
from analytics.security.rbac import Permission, authorize_principal
from backend.app.core.config import get_settings

# Injectable override strictly for FastAPI dependency_overrides in offline tests.
_verifier_override: OIDCVerifier | None = None


def set_oidc_verifier_override(verifier: OIDCVerifier | None) -> None:
    global _verifier_override
    _verifier_override = verifier


@lru_cache(maxsize=4)
def _build_cached_verifier(
    issuer: str, audience: str, jwks_url: str, roles_claim: str
) -> OIDCVerifier:
    cfg = OIDCConfig(issuer=issuer, audience=audience, roles_claim=roles_claim)
    return OIDCVerifier.from_jwks_url(cfg, jwks_url)


def get_oidc_verifier() -> OIDCVerifier:
    if _verifier_override is not None:
        return _verifier_override
    settings = get_settings()
    if not settings.oidc_auth_enabled:
        DEFAULT_METRICS.safety_blocks_total.labels(reason="oidc_disabled").inc()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="OIDC authentication is disabled on this environment.",
        )
    if not (settings.oidc_issuer and settings.oidc_audience and settings.oidc_jwks_url):
        DEFAULT_METRICS.safety_blocks_total.labels(reason="oidc_unconfigured").inc()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="OIDC authentication is not fully configured.",
        )
    try:
        return _build_cached_verifier(
            settings.oidc_issuer,
            settings.oidc_audience,
            settings.oidc_jwks_url,
            settings.oidc_roles_claim,
        )
    except AuthError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Invalid OIDC configuration: {exc}",
        ) from None


def get_current_principal(
    authorization: str | None = Header(default=None),
    verifier: OIDCVerifier = Depends(get_oidc_verifier),
) -> AuthenticatedPrincipal:
    """Validate Bearer RS256 JWT and return the verified AuthenticatedPrincipal."""
    if not authorization or not authorization.startswith("Bearer "):
        DEFAULT_METRICS.safety_blocks_total.labels(reason="missing_bearer_token").inc()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing Bearer authentication token.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    token = authorization[len("Bearer ") :].strip()
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Empty Bearer authentication token.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        return verifier.verify_token(token)
    except AuthError as exc:
        DEFAULT_METRICS.safety_blocks_total.labels(reason="invalid_jwt").inc()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Authentication failed: {exc}",
            headers={"WWW-Authenticate": "Bearer"},
        ) from None


def require_permission(permission: Permission) -> Callable[..., AuthenticatedPrincipal]:
    """Dependency factory enforcing private API enablement, OIDC auth, and RBAC."""

    def _dependency(
        principal: AuthenticatedPrincipal = Depends(get_current_principal),
    ) -> AuthenticatedPrincipal:
        try:
            authorize_principal(principal, permission)
        except AuthError as exc:
            DEFAULT_METRICS.safety_blocks_total.labels(reason="rbac_denied").inc()
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=str(exc),
            ) from None
        return principal

    return _dependency

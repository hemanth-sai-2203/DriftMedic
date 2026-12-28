"""Private authenticated Phase 17 branch-verified remediation API routes (Mode B).

Fail-closed boundaries enforced on EVERY route:
  1. PUBLIC_DEMO_MODE must be False (returns 403 otherwise).
  2. REMEDIATION_PRIVATE_API_ENABLED must be True (returns 403 otherwise).
  3. Valid RS256 OIDC Bearer JWT required via `require_permission(...)`.
  4. Least-privilege RBAC permission verified server-side.
  5. Acting identity strictly derived from verified token subject (never request body).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.orm import Session

from analytics.execution.auth import AuthenticatedPrincipal
from analytics.observability.metrics import DEFAULT_METRICS
from analytics.security.rbac import Permission
from backend.app.core.auth import require_permission
from backend.app.core.config import get_settings
from backend.app.core.database import get_db
from backend.app.schemas.remediation import (
    ApprovalResponse,
    ApproveProposalRequest,
    AuditEventResponse,
    GitHubHandoffResponse,
    HandoffRequest,
    ProposalCreateRequest,
    ProposalListResponse,
    ProposalResponse,
    ProposalUpdateRequest,
    RejectProposalRequest,
    VerificationRunResponse,
    VerifyProposalRequest,
)
from backend.app.services.remediation_service import (
    RemediationConflictError,
    RemediationError,
    RemediationNotFoundError,
    RemediationPolicyError,
    RemediationService,
    RemediationServiceDeps,
)

remediation_router = APIRouter(prefix="/remediation", tags=["remediation-private"])

_deps_override: RemediationServiceDeps | None = None


def set_remediation_deps_override(deps: RemediationServiceDeps | None) -> None:
    """Test hook for injecting mocked Neon/GitHub/git loaders cleanly."""
    global _deps_override
    _deps_override = deps


def _require_private_remediation_enabled() -> None:
    settings = get_settings()
    if settings.public_demo_mode or not settings.remediation_private_api_enabled:
        DEFAULT_METRICS.safety_blocks_total.labels(reason="remediation_private_api_disabled").inc()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Private remediation API is disabled in this environment.",
        )


def _service() -> RemediationService:
    return RemediationService(settings=get_settings(), deps=_deps_override)


def _corr_id(request: Request) -> str | None:
    return request.headers.get("X-Correlation-ID")


def _translate_error(exc: RemediationError) -> HTTPException:
    if isinstance(exc, RemediationNotFoundError):
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    if isinstance(exc, RemediationConflictError):
        return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    if isinstance(exc, RemediationPolicyError):
        DEFAULT_METRICS.safety_blocks_total.labels(reason="remediation_policy_denied").inc()
        return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@remediation_router.get(
    "/proposals",
    response_model=ProposalListResponse,
    dependencies=[Depends(_require_private_remediation_enabled)],
)
def list_proposals(
    incident_id: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    _principal: AuthenticatedPrincipal = Depends(require_permission(Permission.REMEDIATION_READ)),
    db: Session = Depends(get_db),
):
    items, total = _service().list_proposals(
        db,
        incident_id=incident_id,
        status_filter=status_filter,
        offset=offset,
        limit=limit,
    )
    return ProposalListResponse(items=items, total=total, offset=offset, limit=limit)


@remediation_router.post(
    "/proposals",
    response_model=ProposalResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(_require_private_remediation_enabled)],
)
def create_proposal(
    request: Request,
    payload: ProposalCreateRequest,
    principal: AuthenticatedPrincipal = Depends(require_permission(Permission.REMEDIATION_PROPOSE)),
    db: Session = Depends(get_db),
):
    try:
        return _service().create_proposal(
            db,
            principal=principal,
            incident_id=payload.incident_id,
            target_file_path=payload.target_file_path,
            base_commit=payload.base_commit,
            proposed_content=payload.proposed_content,
            patch_description=payload.patch_description,
            rca_hypothesis_id=payload.rca_hypothesis_id,
            evidence_ids=payload.evidence_ids,
            idempotency_key=payload.idempotency_key,
            correlation_id=_corr_id(request),
        )
    except RemediationError as exc:
        raise _translate_error(exc) from None


@remediation_router.get(
    "/proposals/{proposal_id}",
    response_model=ProposalResponse,
    dependencies=[Depends(_require_private_remediation_enabled)],
)
def get_proposal(
    proposal_id: str,
    _principal: AuthenticatedPrincipal = Depends(require_permission(Permission.REMEDIATION_READ)),
    db: Session = Depends(get_db),
):
    try:
        return _service().get_proposal(db, proposal_id)
    except RemediationError as exc:
        raise _translate_error(exc) from None


@remediation_router.patch(
    "/proposals/{proposal_id}",
    response_model=ProposalResponse,
    dependencies=[Depends(_require_private_remediation_enabled)],
)
def update_proposal_candidate(
    request: Request,
    proposal_id: str,
    payload: ProposalUpdateRequest,
    principal: AuthenticatedPrincipal = Depends(require_permission(Permission.REMEDIATION_PROPOSE)),
    db: Session = Depends(get_db),
):
    try:
        return _service().update_proposal_candidate(
            db,
            proposal_id=proposal_id,
            principal=principal,
            proposed_content=payload.proposed_content,
            patch_description=payload.patch_description,
            correlation_id=_corr_id(request),
        )
    except RemediationError as exc:
        raise _translate_error(exc) from None


@remediation_router.post(
    "/proposals/{proposal_id}/validate",
    response_model=ProposalResponse,
    dependencies=[Depends(_require_private_remediation_enabled)],
)
def validate_proposal(
    request: Request,
    proposal_id: str,
    principal: AuthenticatedPrincipal = Depends(require_permission(Permission.REMEDIATION_VALIDATE)),
    db: Session = Depends(get_db),
):
    try:
        return _service().validate_proposal(
            db,
            proposal_id=proposal_id,
            principal=principal,
            correlation_id=_corr_id(request),
        )
    except RemediationError as exc:
        raise _translate_error(exc) from None


@remediation_router.post(
    "/proposals/{proposal_id}/verify",
    response_model=VerificationRunResponse,
    dependencies=[Depends(_require_private_remediation_enabled)],
)
def verify_proposal(
    request: Request,
    proposal_id: str,
    payload: VerifyProposalRequest,
    principal: AuthenticatedPrincipal = Depends(require_permission(Permission.REMEDIATION_VERIFY)),
    db: Session = Depends(get_db),
):
    try:
        return _service().verify_proposal(
            db,
            proposal_id=proposal_id,
            principal=principal,
            idempotency_key=payload.idempotency_key,
            correlation_id=_corr_id(request),
        )
    except RemediationError as exc:
        raise _translate_error(exc) from None


@remediation_router.get(
    "/proposals/{proposal_id}/verification",
    response_model=VerificationRunResponse,
    dependencies=[Depends(_require_private_remediation_enabled)],
)
def get_proposal_verification(
    proposal_id: str,
    _principal: AuthenticatedPrincipal = Depends(require_permission(Permission.REMEDIATION_READ)),
    db: Session = Depends(get_db),
):
    try:
        return _service().get_latest_verification(db, proposal_id)
    except RemediationError as exc:
        raise _translate_error(exc) from None


@remediation_router.post(
    "/proposals/{proposal_id}/approve",
    response_model=ApprovalResponse,
    dependencies=[Depends(_require_private_remediation_enabled)],
)
def approve_proposal(
    request: Request,
    proposal_id: str,
    payload: ApproveProposalRequest,
    principal: AuthenticatedPrincipal = Depends(require_permission(Permission.REMEDIATION_APPROVE)),
    db: Session = Depends(get_db),
):
    try:
        return _service().approve_proposal(
            db,
            proposal_id=proposal_id,
            principal=principal,
            verification_run_id=payload.verification_run_id,
            expected_patch_hash=payload.expected_patch_hash,
            reason=payload.reason,
            correlation_id=_corr_id(request),
        )
    except RemediationError as exc:
        raise _translate_error(exc) from None


@remediation_router.post(
    "/proposals/{proposal_id}/reject",
    response_model=ApprovalResponse,
    dependencies=[Depends(_require_private_remediation_enabled)],
)
def reject_proposal(
    request: Request,
    proposal_id: str,
    payload: RejectProposalRequest,
    principal: AuthenticatedPrincipal = Depends(require_permission(Permission.REMEDIATION_REJECT)),
    db: Session = Depends(get_db),
):
    try:
        return _service().reject_proposal(
            db,
            proposal_id=proposal_id,
            principal=principal,
            reason=payload.reason,
            verification_run_id=payload.verification_run_id,
            correlation_id=_corr_id(request),
        )
    except RemediationError as exc:
        raise _translate_error(exc) from None


@remediation_router.post(
    "/proposals/{proposal_id}/handoff",
    response_model=GitHubHandoffResponse,
    dependencies=[Depends(_require_private_remediation_enabled)],
)
def handoff_proposal(
    request: Request,
    proposal_id: str,
    payload: HandoffRequest,
    principal: AuthenticatedPrincipal = Depends(require_permission(Permission.REMEDIATION_HANDOFF)),
    db: Session = Depends(get_db),
):
    try:
        return _service().handoff_to_github_pr(
            db,
            proposal_id=proposal_id,
            principal=principal,
            source_branch=payload.source_branch,
            idempotency_key=payload.idempotency_key,
            correlation_id=_corr_id(request),
        )
    except RemediationError as exc:
        raise _translate_error(exc) from None


@remediation_router.get(
    "/proposals/{proposal_id}/audit",
    response_model=list[AuditEventResponse],
    dependencies=[Depends(_require_private_remediation_enabled)],
)
def get_proposal_audit(
    proposal_id: str,
    _principal: AuthenticatedPrincipal = Depends(require_permission(Permission.REMEDIATION_READ)),
    db: Session = Depends(get_db),
):
    try:
        return _service().list_audit_events(db, proposal_id)
    except RemediationError as exc:
        raise _translate_error(exc) from None

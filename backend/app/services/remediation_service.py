"""Transaction-safe service layer for Official Phase 17 branch-verified remediation.

Reuses existing Phase 17 modules directly (`patch_validator`, `verifier`,
`approval_gate`, `github_handoff`) and `NeonBranchClient`.
Never duplicates `UnifiedExecutionOrchestrator`.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Callable

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from analytics.branch_remediation.approval_gate import (
    ApprovalError,
    approve_proposal as gate_approve_proposal,
    ensure_pr_handoff_allowed,
)
from analytics.branch_remediation.github_handoff import (
    GitHubHTTPTransport,
    GitHubHttpxTransport,
    create_draft_pr_handoff,
)
from analytics.branch_remediation.models import (
    ApprovalRecord as DomainApprovalRecord,
    DQComparison,
    PatchFileChange,
    ProposalStatus,
    RemediationProposal as DomainProposal,
    VerificationRun as DomainVerificationRun,
    VerificationVerdict,
    sha256_text,
)
from analytics.branch_remediation.patch_validator import (
    DEFAULT_ALLOWED_PREFIXES,
    validate_candidate_patch,
)
from analytics.branch_remediation.verifier import run_branch_verification
from analytics.branch_remediation.workload_executor import (
    PostgresDbtWorkloadExecutor,
    WorkloadExecutionError,
    default_postgres_probe,
)
from analytics.execution.auth import AuthenticatedPrincipal
from analytics.execution.neon_client import (
    NeonBranchClient,
    NeonBranchError,
    NeonBranchRecord,
    NeonHttpxTransport,
)
from analytics.observability.logging import redact_string
from backend.app.core.config import Settings, get_settings
from backend.app.models.incident import Incident
from backend.app.models.remediation import (
    ApprovalRecordORM,
    GitHubHandoffRecord,
    RemediationAuditEvent,
    RemediationProposalRecord,
    VerificationRunRecord,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
GENESIS_HASH = "0" * 64


class RemediationError(RuntimeError):
    """Base domain error for Phase 17 remediation operations."""


class RemediationNotFoundError(RemediationError):
    """Raised when a proposal, incident, or verification run does not exist."""


class RemediationConflictError(RemediationError):
    """Raised on duplicate keys, stale hashes, or invalid concurrent transitions."""


class RemediationPolicyError(RemediationError):
    """Raised on authorization, SoD, path allowlist, or disabled-feature violations."""


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _canonical_audit_bytes(payload: dict[str, Any]) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _validate_allowlisted_repo_path(rel_path: str) -> str:
    norm = rel_path.replace("\\", "/").strip()
    if not norm or norm.startswith("/") or ":" in norm:
        raise RemediationPolicyError(f"Unsafe repository path: '{rel_path}'.")
    p = PurePosixPath(norm)
    if ".." in p.parts:
        raise RemediationPolicyError(f"Path traversal rejected: '{rel_path}'.")
    if p.suffix.lower() != ".sql":
        raise RemediationPolicyError(f"Disallowed file extension for '{rel_path}'; only .sql permitted.")
    if not any(norm.startswith(prefix) for prefix in DEFAULT_ALLOWED_PREFIXES):
        raise RemediationPolicyError(
            f"Path '{rel_path}' is outside allowlisted prefixes {DEFAULT_ALLOWED_PREFIXES}."
        )
    return norm


def load_authoritative_file_at_commit(base_commit: str, relative_path: str) -> str:
    """Load original file content strictly from Git at `base_commit` (never caller-supplied)."""
    norm = _validate_allowlisted_repo_path(relative_path)
    if not base_commit or not all(c in "0123456789abcdefABCDEF" for c in base_commit):
        raise RemediationPolicyError("Invalid base_commit hex identifier.")
    try:
        proc = subprocess.run(
            ["git", "show", f"{base_commit}:{norm}"],
            cwd=str(REPO_ROOT),
            shell=False,
            capture_output=True,
            text=True,
            timeout=15.0,
            check=False,
        )
    except Exception as exc:
        raise RemediationError(
            f"Failed loading authoritative base file: {redact_string(str(exc))}"
        ) from None
    if proc.returncode != 0:
        raise RemediationNotFoundError(
            f"Authoritative file '{norm}' not found at commit '{base_commit}'."
        )
    return proc.stdout


def append_audit_event(
    db: Session,
    *,
    proposal_id: str,
    actor_identity: str,
    action: str,
    previous_state: str | None,
    new_state: str | None,
    patch_hash: str | None = None,
    verification_run_id: str | None = None,
    correlation_id: str | None = None,
    details: dict[str, Any] | None = None,
) -> RemediationAuditEvent:
    """Append a SHA-256 hash-chained tamper-evident event for a proposal."""
    last = (
        db.execute(
            select(RemediationAuditEvent)
            .where(RemediationAuditEvent.proposal_id == proposal_id)
            .order_by(RemediationAuditEvent.seq.desc())
            .limit(1)
        )
        .scalars()
        .first()
    )
    next_seq = (last.seq + 1) if last is not None else 1
    prev_hash = last.event_sha256 if last is not None else GENESIS_HASH
    recorded_at = _utc_now()
    safe_details = details or {}
    canonical = _canonical_audit_bytes(
        {
            "seq": next_seq,
            "proposal_id": proposal_id,
            "actor_identity": actor_identity,
            "action": action,
            "previous_state": previous_state,
            "new_state": new_state,
            "patch_hash": patch_hash,
            "verification_run_id": verification_run_id,
            "correlation_id": correlation_id,
            "prev_event_sha256": prev_hash,
            "details": safe_details,
            "recorded_at": recorded_at.isoformat(),
        }
    )
    event_sha = hashlib.sha256(canonical).hexdigest()
    evt = RemediationAuditEvent(
        seq=next_seq,
        proposal_id=proposal_id,
        actor_identity=actor_identity,
        action=action,
        previous_state=previous_state,
        new_state=new_state,
        patch_hash=patch_hash,
        verification_run_id=verification_run_id,
        correlation_id=correlation_id,
        prev_event_sha256=prev_hash,
        event_sha256=event_sha,
        details_json=safe_details,
        recorded_at=recorded_at,
    )
    db.add(evt)
    return evt


def verify_proposal_audit_chain(events: list[RemediationAuditEvent]) -> bool:
    """Verify monotonic seq and SHA-256 chain continuity across a proposal's audit events."""
    expected_seq = 1
    expected_prev = GENESIS_HASH
    for ev in events:
        if ev.seq != expected_seq or ev.prev_event_sha256 != expected_prev:
            return False
        ts = ev.recorded_at
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        canonical = _canonical_audit_bytes(
            {
                "seq": ev.seq,
                "proposal_id": ev.proposal_id,
                "actor_identity": ev.actor_identity,
                "action": ev.action,
                "previous_state": ev.previous_state,
                "new_state": ev.new_state,
                "patch_hash": ev.patch_hash,
                "verification_run_id": ev.verification_run_id,
                "correlation_id": ev.correlation_id,
                "prev_event_sha256": ev.prev_event_sha256,
                "details": ev.details_json,
                "recorded_at": ts.isoformat(),
            }
        )
        if hashlib.sha256(canonical).hexdigest() != ev.event_sha256:
            return False
        expected_prev = ev.event_sha256
        expected_seq += 1
    return True


def _to_domain_proposal(rec: RemediationProposalRecord) -> DomainProposal:
    return DomainProposal(
        proposal_id=rec.id,
        incident_id=rec.incident_id,
        candidate_patch_id=rec.id,
        target_repository=rec.target_repository,
        base_commit=rec.base_commit,
        base_branch=rec.base_branch,
        target_files=[rec.target_file_path],
        patch_description=rec.patch_description,
        unified_diff=rec.unified_diff,
        patch_hash=rec.patch_hash,
        changed_file_hashes={rec.target_file_path: rec.proposed_content_hash},
        rca_hypothesis_id=rec.rca_hypothesis_id,
        evidence_ids=list(rec.evidence_ids_json or []),
        risk_level=rec.risk_level,
        proposer_id=rec.proposer_identity,
        status=ProposalStatus(rec.status),
        validation_errors=list(rec.errors_json or []),
    )


def _to_domain_verification(vrec: VerificationRunRecord) -> DomainVerificationRun:
    comp_raw = vrec.dq_comparison_json
    comp = DQComparison(**comp_raw) if isinstance(comp_raw, dict) else None
    return DomainVerificationRun(
        run_id=vrec.id,
        proposal_id=vrec.proposal_id,
        disposable_branch_id=vrec.child_branch_id,
        parent_branch_id=vrec.parent_branch_id,
        base_commit=vrec.base_commit,
        patch_hash=vrec.patch_hash,
        before_state=dict(vrec.before_metrics_json or {}),
        after_state=dict(vrec.after_metrics_json or {}),
        dq_comparison=comp,
        verdict=VerificationVerdict(vrec.verdict),
        diagnostics=list(vrec.diagnostics_json or []),
        branch_cleaned_up=vrec.branch_cleaned_up,
        live_mode=vrec.live_mode,
    )


def _to_domain_approval(arec: ApprovalRecordORM) -> DomainApprovalRecord:
    return DomainApprovalRecord(
        proposal_id=arec.proposal_id,
        verification_run_id=arec.verification_run_id,
        approver_id=arec.approver_identity,
        decision=arec.decision,
        approved_patch_hash=arec.patch_hash,
        rejection_reason=arec.reason,
    )


@dataclass
class RemediationServiceDeps:
    """Injectable adapters for deterministic offline testing without touching live services."""

    file_loader: Callable[[str, str], str] = load_authoritative_file_at_commit
    neon_client_factory: Callable[[Settings], NeonBranchClient] | None = None
    workload_executor: Callable[[str, RemediationProposalRecord], tuple[dict[str, Any], dict[str, Any]]] | None = None
    branch_workload_executor: Callable[
        [NeonBranchRecord, NeonBranchClient, RemediationProposalRecord],
        tuple[dict[str, Any], dict[str, Any]],
    ] | None = None
    github_transport_factory: Callable[[Settings], GitHubHTTPTransport] | None = None


def _default_workload_executor(
    settings: Settings,
    *,
    file_loader: Callable[[str, str], str] = load_authoritative_file_at_commit,
) -> Callable[
    [NeonBranchRecord, NeonBranchClient, RemediationProposalRecord],
    tuple[dict[str, Any], dict[str, Any]],
]:
    """Bind the real PostgreSQL/dbt workload executor when live verification is enabled.

    Fails closed when `BRANCH_VERIFICATION_LIVE_ENABLED` is False. Never returns a
    mock or dummy executor as the default runtime implementation.
    """
    if not settings.branch_verification_live_enabled:
        raise RemediationPolicyError(
            "BRANCH_VERIFICATION_LIVE_ENABLED is False. Default PostgreSQL/dbt workload executor is disabled."
        )
    try:
        executor = PostgresDbtWorkloadExecutor(
            repo_root=REPO_ROOT,
            database_name=settings.neon_database_name,
            role_name=settings.neon_verification_role_name or None,
            dbt_executable=settings.dbt_executable,
            selectors=settings.dbt_verify_selectors,
            command_timeout_seconds=settings.dbt_verify_timeout_seconds,
            db_probe=default_postgres_probe,
        )
    except WorkloadExecutionError as exc:
        raise RemediationPolicyError(str(exc)) from None

    def _run(
        branch: NeonBranchRecord,
        neon_client: NeonBranchClient,
        rec: RemediationProposalRecord,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        orig_content = file_loader(rec.base_commit, rec.target_file_path)
        return executor.execute(
            branch=branch,
            neon_client=neon_client,
            changes=[
                PatchFileChange(
                    relative_path=rec.target_file_path,
                    original_content=orig_content,
                    proposed_content=rec.proposed_content,
                )
            ],
        )

    return _run


def _default_neon_client(settings: Settings) -> NeonBranchClient:
    if not settings.branch_verification_live_enabled:
        raise RemediationPolicyError(
            "BRANCH_VERIFICATION_LIVE_ENABLED is False. Live Neon branch verification is disabled."
        )
    if not (
        settings.neon_project_id
        and settings.neon_approved_parent_branch_id
        and settings.neon_api_key
    ):
        raise RemediationPolicyError(
            "Neon live verification requires NEON_PROJECT_ID, NEON_APPROVED_PARENT_BRANCH_ID, and NEON_API_KEY."
        )
    transport = NeonHttpxTransport(api_key=settings.neon_api_key)
    return NeonBranchClient(
        project_id=settings.neon_project_id,
        approved_parent_branch_id=settings.neon_approved_parent_branch_id,
        transport=transport,
    )


def _default_github_transport(settings: Settings) -> GitHubHTTPTransport:
    if not settings.github_pr_live_enabled:
        raise RemediationPolicyError(
            "GITHUB_PR_LIVE_ENABLED is False. Live GitHub PR creation is disabled."
        )
    if not settings.github_token:
        raise RemediationPolicyError("GITHUB_TOKEN is required for live GitHub PR handoff.")
    return GitHubHttpxTransport(token=settings.github_token)


def _lock_proposal(db: Session, proposal_id: str) -> RemediationProposalRecord:
    stmt = select(RemediationProposalRecord).where(RemediationProposalRecord.id == proposal_id)
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        stmt = stmt.with_for_update()
    rec = db.execute(stmt).scalars().first()
    if rec is None:
        raise RemediationNotFoundError(f"Remediation proposal '{proposal_id}' not found.")
    return rec


class RemediationService:
    """Orchestrates persistent Phase 17 remediation proposals, verification, approvals, and PR handoff."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        deps: RemediationServiceDeps | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.deps = deps or RemediationServiceDeps()

    def _compute_initial_hashes(
        self, *, base_commit: str, target_file_path: str, proposed_content: str
    ) -> tuple[str, str, str, str]:
        orig_content = self.deps.file_loader(base_commit, target_file_path)
        orig_hash = sha256_text(orig_content)
        prop_hash = sha256_text(proposed_content)
        val = validate_candidate_patch(
            [
                PatchFileChange(
                    relative_path=target_file_path,
                    original_content=orig_content,
                    proposed_content=proposed_content,
                )
            ],
            expected_base_commit=base_commit,
            actual_base_commit=base_commit,
            allow_masking_warnings=False,
        )
        return orig_content, orig_hash, prop_hash, val.patch_hash

    def create_proposal(
        self,
        db: Session,
        *,
        principal: AuthenticatedPrincipal,
        incident_id: str,
        target_file_path: str,
        base_commit: str,
        proposed_content: str,
        patch_description: str,
        rca_hypothesis_id: str | None = None,
        evidence_ids: list[str] | None = None,
        idempotency_key: str | None = None,
        correlation_id: str | None = None,
    ) -> RemediationProposalRecord:
        norm_path = _validate_allowlisted_repo_path(target_file_path)
        if not self.settings.remediation_target_repository:
            raise RemediationPolicyError(
                "REMEDIATION_TARGET_REPOSITORY must be configured on the server."
            )
        if (
            self.settings.remediation_approved_base_commit
            and base_commit != self.settings.remediation_approved_base_commit
        ):
            raise RemediationPolicyError(
                f"base_commit '{base_commit}' does not match approved base commit."
            )

        if idempotency_key:
            existing = (
                db.execute(
                    select(RemediationProposalRecord).where(
                        RemediationProposalRecord.idempotency_key == idempotency_key
                    )
                )
                .scalars()
                .first()
            )
            if existing is not None:
                return existing

        incident = db.get(Incident, incident_id)
        if incident is None:
            raise RemediationNotFoundError(f"Incident '{incident_id}' not found.")

        _, orig_hash, prop_hash, patch_hash = self._compute_initial_hashes(
            base_commit=base_commit,
            target_file_path=norm_path,
            proposed_content=proposed_content,
        )

        rec = RemediationProposalRecord(
            incident_id=incident_id,
            idempotency_key=idempotency_key,
            proposer_identity=principal.identity_key,
            target_repository=self.settings.remediation_target_repository,
            base_branch=self.settings.remediation_base_branch,
            base_commit=base_commit,
            target_file_path=norm_path,
            patch_description=patch_description.strip(),
            original_content_hash=orig_hash,
            proposed_content_hash=prop_hash,
            proposed_content=proposed_content,
            patch_hash=patch_hash,
            unified_diff="",
            status=ProposalStatus.PROPOSED.value,
            risk_level="MEDIUM",
            rca_hypothesis_id=rca_hypothesis_id,
            evidence_ids_json=list(evidence_ids or []),
        )
        db.add(rec)
        try:
            db.flush()
            append_audit_event(
                db,
                proposal_id=rec.id,
                actor_identity=principal.identity_key,
                action="PROPOSAL_CREATED",
                previous_state=None,
                new_state=ProposalStatus.PROPOSED.value,
                patch_hash=patch_hash,
                correlation_id=correlation_id,
                details={"target_file_path": norm_path, "base_commit": base_commit},
            )
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise RemediationConflictError(f"Duplicate proposal conflict: {exc.orig}") from None
        db.refresh(rec)
        return rec

    def update_proposal_candidate(
        self,
        db: Session,
        *,
        proposal_id: str,
        principal: AuthenticatedPrincipal,
        proposed_content: str,
        patch_description: str | None = None,
        correlation_id: str | None = None,
    ) -> RemediationProposalRecord:
        """Update candidate SQL before PR handoff; invalidates prior verification/approval."""
        rec = _lock_proposal(db, proposal_id)
        if rec.status == ProposalStatus.PR_CREATED.value:
            raise RemediationConflictError("Cannot modify proposal after PR creation.")

        prev_status = rec.status
        _, orig_hash, prop_hash, new_patch_hash = self._compute_initial_hashes(
            base_commit=rec.base_commit,
            target_file_path=rec.target_file_path,
            proposed_content=proposed_content,
        )
        rec.original_content_hash = orig_hash
        rec.proposed_content = proposed_content
        rec.proposed_content_hash = prop_hash
        rec.patch_hash = new_patch_hash
        if patch_description is not None:
            rec.patch_description = patch_description.strip()
        rec.unified_diff = ""
        rec.warnings_json = []
        rec.errors_json = []
        rec.destructive_findings_json = []
        rec.risk_level = "MEDIUM"
        rec.status = ProposalStatus.PROPOSED.value
        rec.updated_at = _utc_now()

        append_audit_event(
            db,
            proposal_id=rec.id,
            actor_identity=principal.identity_key,
            action="PROPOSAL_CANDIDATE_UPDATED",
            previous_state=prev_status,
            new_state=ProposalStatus.PROPOSED.value,
            patch_hash=new_patch_hash,
            correlation_id=correlation_id,
            details={"invalidated_prior_verification_and_approval": True},
        )
        db.commit()
        db.refresh(rec)
        return rec

    def get_proposal(self, db: Session, proposal_id: str) -> RemediationProposalRecord:
        rec = db.get(RemediationProposalRecord, proposal_id)
        if rec is None:
            raise RemediationNotFoundError(f"Remediation proposal '{proposal_id}' not found.")
        return rec

    def list_proposals(
        self,
        db: Session,
        *,
        incident_id: str | None = None,
        status_filter: str | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> tuple[list[RemediationProposalRecord], int]:
        stmt = select(RemediationProposalRecord)
        count_stmt = select(func.count(RemediationProposalRecord.id))
        if incident_id:
            stmt = stmt.where(RemediationProposalRecord.incident_id == incident_id)
            count_stmt = count_stmt.where(RemediationProposalRecord.incident_id == incident_id)
        if status_filter:
            stmt = stmt.where(RemediationProposalRecord.status == status_filter)
            count_stmt = count_stmt.where(RemediationProposalRecord.status == status_filter)
        total = int(db.execute(count_stmt).scalar_one())
        items = list(
            db.execute(
                stmt.order_by(RemediationProposalRecord.created_at.desc())
                .offset(offset)
                .limit(limit)
            )
            .scalars()
            .all()
        )
        return items, total

    def validate_proposal(
        self,
        db: Session,
        *,
        proposal_id: str,
        principal: AuthenticatedPrincipal,
        correlation_id: str | None = None,
    ) -> RemediationProposalRecord:
        rec = _lock_proposal(db, proposal_id)
        if rec.status in (ProposalStatus.APPROVED.value, ProposalStatus.PR_CREATED.value):
            raise RemediationConflictError(
                f"Cannot re-validate proposal in terminal/approved state '{rec.status}'."
            )
        prev_status = rec.status
        orig_content = self.deps.file_loader(rec.base_commit, rec.target_file_path)
        actual_orig_hash = sha256_text(orig_content)
        if actual_orig_hash != rec.original_content_hash:
            rec.status = ProposalStatus.VALIDATION_FAILED.value
            rec.errors_json = ["Base file content hash changed since proposal creation."]
            append_audit_event(
                db,
                proposal_id=rec.id,
                actor_identity=principal.identity_key,
                action="PROPOSAL_VALIDATION_FAILED",
                previous_state=prev_status,
                new_state=rec.status,
                patch_hash=rec.patch_hash,
                correlation_id=correlation_id,
                details={"reason": "original_content_hash_mismatch"},
            )
            db.commit()
            db.refresh(rec)
            return rec

        val = validate_candidate_patch(
            [
                PatchFileChange(
                    relative_path=rec.target_file_path,
                    original_content=orig_content,
                    proposed_content=rec.proposed_content,
                )
            ],
            expected_base_commit=rec.base_commit,
            actual_base_commit=rec.base_commit,
            allow_masking_warnings=False,
        )
        rec.patch_hash = val.patch_hash
        rec.unified_diff = val.unified_diff
        rec.risk_level = val.risk_level
        rec.warnings_json = list(val.masking_warnings)
        rec.errors_json = list(val.errors)
        rec.destructive_findings_json = list(val.destructive_findings)
        rec.status = (
            ProposalStatus.VALIDATED.value if val.valid else ProposalStatus.VALIDATION_FAILED.value
        )
        rec.updated_at = _utc_now()

        append_audit_event(
            db,
            proposal_id=rec.id,
            actor_identity=principal.identity_key,
            action="PROPOSAL_VALIDATED" if val.valid else "PROPOSAL_VALIDATION_FAILED",
            previous_state=prev_status,
            new_state=rec.status,
            patch_hash=rec.patch_hash,
            correlation_id=correlation_id,
            details={"valid": val.valid, "risk_level": val.risk_level},
        )
        db.commit()
        db.refresh(rec)
        return rec

    def verify_proposal(
        self,
        db: Session,
        *,
        proposal_id: str,
        principal: AuthenticatedPrincipal,
        idempotency_key: str | None = None,
        correlation_id: str | None = None,
    ) -> VerificationRunRecord:
        rec = _lock_proposal(db, proposal_id)
        if idempotency_key:
            existing = (
                db.execute(
                    select(VerificationRunRecord).where(
                        VerificationRunRecord.proposal_id == proposal_id,
                        VerificationRunRecord.idempotency_key == idempotency_key,
                    )
                )
                .scalars()
                .first()
            )
            if existing is not None:
                return existing

        if rec.status != ProposalStatus.VALIDATED.value:
            raise RemediationConflictError(
                f"Proposal must be VALIDATED before branch verification; got '{rec.status}'."
            )

        neon_client = (
            self.deps.neon_client_factory(self.settings)
            if self.deps.neon_client_factory is not None
            else _default_neon_client(self.settings)
        )
        branch_exec_fn = self.deps.branch_workload_executor
        legacy_exec_fn = self.deps.workload_executor
        if branch_exec_fn is None and legacy_exec_fn is None:
            branch_exec_fn = _default_workload_executor(
                self.settings,
                file_loader=self.deps.file_loader,
            )

        prev_status = rec.status
        rec.status = ProposalStatus.BRANCH_VERIFICATION_RUNNING.value
        rec.updated_at = _utc_now()
        run_id = f"vrun_{uuid.uuid4().hex[:16]}"
        append_audit_event(
            db,
            proposal_id=rec.id,
            actor_identity=principal.identity_key,
            action="VERIFICATION_STARTED",
            previous_state=prev_status,
            new_state=ProposalStatus.BRANCH_VERIFICATION_RUNNING.value,
            patch_hash=rec.patch_hash,
            verification_run_id=run_id,
            correlation_id=correlation_id,
        )
        db.commit()

        domain_proposal = _to_domain_proposal(rec)
        # Re-mark domain copy VALIDATED because `run_branch_verification` requires VALIDATED entry state.
        domain_proposal.status = ProposalStatus.VALIDATED
        started_at = _utc_now()
        vrun = run_branch_verification(
            run_id=run_id,
            proposal=domain_proposal,
            neon_client=neon_client,
            execute_workload=(
                (lambda branch_id: legacy_exec_fn(branch_id, rec))
                if branch_exec_fn is None and legacy_exec_fn is not None
                else None
            ),
            execute_branch_workload=(
                (lambda branch, client: branch_exec_fn(branch, client, rec))
                if branch_exec_fn is not None
                else None
            ),
            masking_warnings=list(rec.warnings_json or []),
            live_enabled=self.settings.branch_verification_live_enabled,
        )
        completed_at = _utc_now()

        cleanup_status = (
            "DELETED"
            if vrun.branch_cleaned_up
            else ("NOT_CREATED" if vrun.disposable_branch_id is None else "CLEANUP_FAILED")
        )
        cleanup_err = next(
            (d for d in vrun.diagnostics if "Branch cleanup failed:" in d), None
        )

        if cleanup_status == "CLEANUP_FAILED":
            next_status = ProposalStatus.CLEANUP_FAILED.value
        elif vrun.verdict in (
            VerificationVerdict.VERIFIED,
            VerificationVerdict.VERIFIED_WITH_WARNINGS,
        ):
            next_status = ProposalStatus.AWAITING_APPROVAL.value
        else:
            next_status = ProposalStatus.VERIFICATION_FAILED.value

        vrec = VerificationRunRecord(
            id=vrun.run_id,
            proposal_id=rec.id,
            idempotency_key=idempotency_key,
            requested_by_identity=principal.identity_key,
            parent_branch_id=vrun.parent_branch_id,
            child_branch_id=vrun.disposable_branch_id,
            base_commit=vrun.base_commit,
            patch_hash=vrun.patch_hash,
            status="COMPLETED",
            verdict=vrun.verdict.value,
            before_metrics_json=vrun.before_state,
            after_metrics_json=vrun.after_state,
            dq_comparison_json=vrun.dq_comparison.to_dict() if vrun.dq_comparison else None,
            sql_dbt_results_json={
                "before_dbt_status": vrun.before_state.get("dbt_status"),
                "after_dbt_status": vrun.after_state.get("dbt_status"),
            },
            evidence_json={
                "before_failed_rules": vrun.before_state.get("failed_rules", []),
                "after_failed_rules": vrun.after_state.get("failed_rules", []),
            },
            diagnostics_json=list(vrun.diagnostics),
            branch_cleaned_up=vrun.branch_cleaned_up,
            cleanup_status=cleanup_status,
            cleanup_error=cleanup_err,
            live_mode=vrun.live_mode,
            started_at=started_at,
            completed_at=completed_at,
        )
        db.add(vrec)
        rec = _lock_proposal(db, proposal_id)
        rec.status = next_status
        rec.updated_at = completed_at
        append_audit_event(
            db,
            proposal_id=rec.id,
            actor_identity=principal.identity_key,
            action="VERIFICATION_FINISHED",
            previous_state=ProposalStatus.BRANCH_VERIFICATION_RUNNING.value,
            new_state=next_status,
            patch_hash=rec.patch_hash,
            verification_run_id=vrec.id,
            correlation_id=correlation_id,
            details={"verdict": vrun.verdict.value, "cleanup_status": cleanup_status},
        )
        db.commit()
        db.refresh(vrec)
        return vrec

    def get_latest_verification(
        self, db: Session, proposal_id: str
    ) -> VerificationRunRecord:
        self.get_proposal(db, proposal_id)
        vrec = (
            db.execute(
                select(VerificationRunRecord)
                .where(VerificationRunRecord.proposal_id == proposal_id)
                .order_by(VerificationRunRecord.started_at.desc())
                .limit(1)
            )
            .scalars()
            .first()
        )
        if vrec is None:
            raise RemediationNotFoundError(
                f"No verification run found for proposal '{proposal_id}'."
            )
        return vrec

    def approve_proposal(
        self,
        db: Session,
        *,
        proposal_id: str,
        principal: AuthenticatedPrincipal,
        verification_run_id: str,
        expected_patch_hash: str,
        reason: str | None = None,
        correlation_id: str | None = None,
    ) -> ApprovalRecordORM:
        rec = _lock_proposal(db, proposal_id)
        if rec.status == ProposalStatus.APPROVED.value:
            raise RemediationConflictError("Proposal has already been approved.")
        if expected_patch_hash != rec.patch_hash:
            raise RemediationConflictError(
                "Patch hash mismatch: caller expected_patch_hash does not match latest proposal patch hash."
            )
        vrec = db.get(VerificationRunRecord, verification_run_id)
        if vrec is None or vrec.proposal_id != rec.id:
            raise RemediationNotFoundError(
                f"Verification run '{verification_run_id}' not found for proposal '{proposal_id}'."
            )
        if not vrec.branch_cleaned_up:
            raise RemediationConflictError(
                "Cannot approve proposal when temporary verification branch cleanup did not succeed."
            )

        domain_proposal = _to_domain_proposal(rec)
        domain_verification = _to_domain_verification(vrec)
        try:
            gate_approval = gate_approve_proposal(
                proposal=domain_proposal,
                verification=domain_verification,
                approver_id=principal.identity_key,
                decision="APPROVED",
                rejection_reason=None,
            )
        except ApprovalError as exc:
            raise RemediationPolicyError(str(exc)) from None

        prev_status = rec.status
        rec.status = domain_proposal.status.value
        rec.updated_at = _utc_now()
        arec = ApprovalRecordORM(
            proposal_id=rec.id,
            verification_run_id=vrec.id,
            patch_hash=gate_approval.approved_patch_hash,
            approver_identity=principal.identity_key,
            decision="APPROVED",
            reason=reason,
        )
        db.add(arec)
        try:
            db.flush()
            append_audit_event(
                db,
                proposal_id=rec.id,
                actor_identity=principal.identity_key,
                action="PROPOSAL_APPROVED",
                previous_state=prev_status,
                new_state=rec.status,
                patch_hash=rec.patch_hash,
                verification_run_id=vrec.id,
                correlation_id=correlation_id,
                details={"reason": reason},
            )
            db.commit()
        except IntegrityError:
            db.rollback()
            raise RemediationConflictError("Duplicate approval record detected.") from None
        db.refresh(arec)
        return arec

    def reject_proposal(
        self,
        db: Session,
        *,
        proposal_id: str,
        principal: AuthenticatedPrincipal,
        reason: str,
        verification_run_id: str | None = None,
        correlation_id: str | None = None,
    ) -> ApprovalRecordORM:
        rec = _lock_proposal(db, proposal_id)
        if rec.status == ProposalStatus.PR_CREATED.value:
            raise RemediationConflictError("Cannot reject a proposal after PR creation.")
        if principal.identity_key == rec.proposer_identity:
            raise RemediationPolicyError(
                "Separation-of-duties violation: proposer cannot self-review their own proposal."
            )
        vrec = (
            db.get(VerificationRunRecord, verification_run_id)
            if verification_run_id
            else (
                db.execute(
                    select(VerificationRunRecord)
                    .where(VerificationRunRecord.proposal_id == rec.id)
                    .order_by(VerificationRunRecord.started_at.desc())
                    .limit(1)
                )
                .scalars()
                .first()
            )
        )
        if vrec is None or vrec.proposal_id != rec.id:
            raise RemediationNotFoundError(
                f"Rejection requires an associated verification run for proposal '{proposal_id}'."
            )

        prev_status = rec.status
        rec.status = ProposalStatus.REJECTED.value
        rec.updated_at = _utc_now()
        arec = ApprovalRecordORM(
            proposal_id=rec.id,
            verification_run_id=vrec.id,
            patch_hash=rec.patch_hash,
            approver_identity=principal.identity_key,
            decision="REJECTED",
            reason=reason,
        )
        db.add(arec)
        try:
            db.flush()
            append_audit_event(
                db,
                proposal_id=rec.id,
                actor_identity=principal.identity_key,
                action="PROPOSAL_REJECTED",
                previous_state=prev_status,
                new_state=rec.status,
                patch_hash=rec.patch_hash,
                verification_run_id=vrec.id,
                correlation_id=correlation_id,
                details={"reason": reason},
            )
            db.commit()
        except IntegrityError:
            db.rollback()
            raise RemediationConflictError("Duplicate rejection record detected.") from None
        db.refresh(arec)
        return arec

    def handoff_to_github_pr(
        self,
        db: Session,
        *,
        proposal_id: str,
        principal: AuthenticatedPrincipal,
        source_branch: str | None = None,
        idempotency_key: str | None = None,
        correlation_id: str | None = None,
    ) -> GitHubHandoffRecord:
        rec = _lock_proposal(db, proposal_id)
        existing = (
            db.execute(
                select(GitHubHandoffRecord).where(
                    GitHubHandoffRecord.proposal_id == proposal_id
                )
            )
            .scalars()
            .first()
        )
        if existing is not None:
            return existing
        if idempotency_key:
            dup = (
                db.execute(
                    select(GitHubHandoffRecord).where(
                        GitHubHandoffRecord.idempotency_key == idempotency_key
                    )
                )
                .scalars()
                .first()
            )
            if dup is not None:
                return dup

        approval_orm = (
            db.execute(
                select(ApprovalRecordORM)
                .where(
                    ApprovalRecordORM.proposal_id == proposal_id,
                    ApprovalRecordORM.decision == "APPROVED",
                )
                .order_by(ApprovalRecordORM.recorded_at.desc())
                .limit(1)
            )
            .scalars()
            .first()
        )
        if approval_orm is None:
            raise RemediationConflictError("Proposal has no APPROVED record for GitHub handoff.")

        vrec = db.get(VerificationRunRecord, approval_orm.verification_run_id)
        if vrec is None:
            raise RemediationNotFoundError("Verification run linked to approval not found.")

        domain_proposal = _to_domain_proposal(rec)
        domain_approval = _to_domain_approval(approval_orm)
        domain_verification = _to_domain_verification(vrec)
        try:
            ensure_pr_handoff_allowed(
                domain_proposal,
                domain_approval,
                domain_verification,
                require_branch_cleanup=True,
            )
        except ApprovalError as exc:
            raise RemediationPolicyError(str(exc)) from None

        transport = (
            self.deps.github_transport_factory(self.settings)
            if self.deps.github_transport_factory is not None
            else _default_github_transport(self.settings)
        )
        branch_name = (source_branch or f"driftmedic/fix-{rec.id[:12]}").strip()
        orig_content = self.deps.file_loader(rec.base_commit, rec.target_file_path)
        prev_status = rec.status

        try:
            handoff = create_draft_pr_handoff(
                proposal=domain_proposal,
                verification=domain_verification,
                approval=domain_approval,
                source_branch=branch_name,
                transport=transport,
                live_enabled=self.settings.github_pr_live_enabled,
                file_changes=[
                    PatchFileChange(
                        relative_path=rec.target_file_path,
                        original_content=orig_content,
                        proposed_content=rec.proposed_content,
                    )
                ],
                require_branch_cleanup=True,
            )
        except ApprovalError as exc:
            raise RemediationPolicyError(str(exc)) from None

        next_status = (
            ProposalStatus.PR_CREATED.value
            if handoff.creation_status == "CREATED"
            else ProposalStatus.HANDOFF_FAILED.value
        )
        hrec = GitHubHandoffRecord(
            proposal_id=rec.id,
            verification_run_id=vrec.id,
            idempotency_key=idempotency_key,
            approved_patch_hash=rec.patch_hash,
            repository=handoff.repository,
            source_branch=handoff.source_branch,
            target_branch=handoff.target_branch,
            pr_number=handoff.pr_number,
            pr_url=handoff.pr_url,
            draft=True,
            status=handoff.creation_status,
            error_message=handoff.error_message,
            requested_by_identity=principal.identity_key,
        )
        db.add(hrec)
        rec.status = next_status
        rec.updated_at = _utc_now()
        try:
            db.flush()
            append_audit_event(
                db,
                proposal_id=rec.id,
                actor_identity=principal.identity_key,
                action="PR_HANDOFF_CREATED" if handoff.creation_status == "CREATED" else "PR_HANDOFF_FAILED",
                previous_state=prev_status,
                new_state=next_status,
                patch_hash=rec.patch_hash,
                verification_run_id=vrec.id,
                correlation_id=correlation_id,
                details={
                    "source_branch": branch_name,
                    "pr_number": handoff.pr_number,
                    "status": handoff.creation_status,
                },
            )
            db.commit()
        except IntegrityError:
            db.rollback()
            raise RemediationConflictError("Duplicate GitHub handoff conflict.") from None
        db.refresh(hrec)
        return hrec

    def list_audit_events(
        self, db: Session, proposal_id: str
    ) -> list[RemediationAuditEvent]:
        self.get_proposal(db, proposal_id)
        return list(
            db.execute(
                select(RemediationAuditEvent)
                .where(RemediationAuditEvent.proposal_id == proposal_id)
                .order_by(RemediationAuditEvent.seq.asc())
            )
            .scalars()
            .all()
        )

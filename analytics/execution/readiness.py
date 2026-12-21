"""Phase 17: Comprehensive fail-closed preflight readiness verifier."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from analytics.execution.auth import AuthenticatedPrincipal, AuthError, OIDCVerifier, authorize_sod
from analytics.execution.dbt_adapter import DbtReadOnlyAdapter
from analytics.execution.query_catalogue import QueryTemplate, get_query_template
from analytics.execution.run_models import OrchestrationError, get_execution_flags
from analytics.remediation.models import ActionStatus, Recommendation
from analytics.remediation.reports import RemediationReportManager
from analytics.sandbox.artifacts import ArtifactBundleManager
from analytics.sandbox.models import ArtifactBundleManifest, SandboxError


def _parse_iso_utc(value: str) -> datetime:
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def assert_all_live_flags_disabled() -> dict[str, bool]:
    flags = get_execution_flags()
    enabled = [k for k, v in flags.items() if v is not False]
    if enabled:
        raise OrchestrationError(
            f"SECURITY_BLOCKED: live execution flag(s) must remain False in Phase 17: {enabled}"
        )
    return flags


def run_preflight_checks(
    *,
    bundle_path: Path,
    recommendation_id: str,
    bundle_manager: ArtifactBundleManager,
    oidc_verifier: OIDCVerifier,
    submitter_token: str,
    approver_token: str,
    executor_token: str,
    dbt_project_dir: Path,
    max_plan_age_hours: int = 168,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    """Verify every Phase 12-16 prerequisite before allowing mocked orchestration."""
    flags = assert_all_live_flags_disabled()

    # 1. Verify Phase 15 artifact bundle & upstream SHA-256 checksums
    try:
        bundle: ArtifactBundleManifest = bundle_manager.verify_bundle(bundle_path)
    except SandboxError as exc:
        raise OrchestrationError(f"Bundle verification failed: {exc}") from exc

    # 2. Load Phase 14 remediation plan and target recommendation
    plan = RemediationReportManager().load_plan_object(bundle.remediation_plan_ref.path)
    rec: Recommendation | None = next(
        (r for r in plan.recommendations if r.recommendation_id == recommendation_id),
        None,
    )
    if rec is None:
        raise OrchestrationError(f"Recommendation '{recommendation_id}' not found in plan '{plan.plan_id}'.")

    if rec.status != ActionStatus.READY_FOR_EXECUTION:
        raise OrchestrationError(
            f"Recommendation '{rec.recommendation_id}' status is '{rec.status.value}'; "
            "expected READY_FOR_EXECUTION."
        )
    if rec.dry_run_result is None or not rec.dry_run_result.preconditions_passed:
        raise OrchestrationError("Recommendation lacks a passing Phase 14 dry-run result.")
    if rec.dry_run_result.data_modified is not False:
        raise OrchestrationError("Phase 14 dry-run unexpectedly reported data_modified=True.")

    # 3. Verify approval TTL
    now = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
    if now - _parse_iso_utc(plan.completed_at_utc) > timedelta(hours=max_plan_age_hours):
        raise OrchestrationError(
            f"Remediation plan '{plan.plan_id}' approval window expired (>{max_plan_age_hours}h)."
        )

    # 4. Verify OIDC tokens (never trust CLI-supplied roles!)
    try:
        p_sub: AuthenticatedPrincipal = oidc_verifier.verify_token(submitter_token, now_utc=now)
        p_app: AuthenticatedPrincipal = oidc_verifier.verify_token(approver_token, now_utc=now)
        p_exe: AuthenticatedPrincipal = oidc_verifier.verify_token(executor_token, now_utc=now)
        authorize_sod(
            submitter=p_sub,
            approver=p_app,
            executor=p_exe,
            required_approver_roles=rec.risk_assessment.required_authorization,
        )
    except AuthError as exc:
        raise OrchestrationError(f"Identity/SoD verification failed: {exc}") from exc

    # 5. Verify fixed read-only query template exists for action
    template: QueryTemplate = get_query_template(rec.action_id)

    # 6. Static read-only safety check on dbt project
    dbt_scan = DbtReadOnlyAdapter.inspect_project_read_only(dbt_project_dir)
    if not dbt_scan["read_only_safe"]:
        raise OrchestrationError(
            f"dbt project failed read-only static safety check: {dbt_scan['findings']}"
        )

    return {
        "flags": flags,
        "bundle": bundle,
        "plan": plan,
        "recommendation": rec,
        "submitter": p_sub,
        "approver": p_app,
        "executor": p_exe,
        "query_template": template,
        "dbt_scan": dbt_scan,
    }

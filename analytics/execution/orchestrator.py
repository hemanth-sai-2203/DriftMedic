"""Phase 17: Unified mocked execution orchestrator connecting Phases 12-16.

Runs strictly offline with injected/mocked adapters (OIDC verifier, signed audit
log, Neon HTTP transport, PostgreSQL connection factory, dbt runner, and Phase 15
sandbox). Zero live network, DB, SQL, or dbt subprocess calls occur.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from analytics.execution.audit_log import SignedAuditLog
from analytics.execution.auth import OIDCVerifier
from analytics.execution.dbt_adapter import DbtReadOnlyAdapter
from analytics.execution.neon_client import (
    NeonBranchClient,
    NeonBranchRecord,
    NeonHTTPTransport,
)
from analytics.execution.postgres_adapter import ReadOnlyPostgresAdapter
from analytics.execution.query_catalogue import default_params_for_action
from analytics.execution.readiness import assert_all_live_flags_disabled, run_preflight_checks
from analytics.execution.run_models import (
    ALLOWED_RUN_TRANSITIONS,
    ExecutionContext,
    ExecutionFailure,
    ExecutionReceipt,
    ExecutionRun,
    ExecutionRunManifest,
    ExecutionRunStatus,
    ExecutionStep,
    ExecutionVerification,
    OrchestrationError,
    get_execution_flags,
)
from analytics.fault_injection.isolation import DEFAULT_BASELINE_DIR, REPO_ROOT
from analytics.fault_injection.manifests import write_deterministic_json
from analytics.sandbox.artifacts import ArtifactBundleManager

DEFAULT_ORCHESTRATION_ROOT = REPO_ROOT / "data" / "processed" / "execution_runs"


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def compute_run_idempotency_key(*, bundle_id: str, recommendation_id: str) -> str:
    return hashlib.sha256(f"p17:{bundle_id}:{recommendation_id}".encode("utf-8")).hexdigest()


def _transition(
    run: ExecutionRun,
    new_status: ExecutionRunStatus,
    *,
    actor: str,
    reason: str,
    audit_log: SignedAuditLog | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    allowed = ALLOWED_RUN_TRANSITIONS.get(run.status, frozenset())
    if new_status not in allowed:
        raise OrchestrationError(
            f"Invalid orchestration transition for '{run.run_id}': "
            f"{run.status.value} -> {new_status.value}."
        )
    ts = _utc_now()
    event_sha: str | None = None
    if audit_log is not None:
        rec = audit_log.append(
            event_type=new_status.value,
            actor_sub=actor,
            details={"run_id": run.run_id, "reason": reason, **(details or {})},
            timestamp_utc=ts,
        )
        event_sha = rec["event_sha256"]
    run.steps.append(
        ExecutionStep(
            from_status=run.status.value,
            to_status=new_status.value,
            actor=actor,
            reason=reason,
            timestamp_utc=ts,
            audit_event_sha256=event_sha,
        )
    )
    run.status = new_status


class UnifiedExecutionOrchestrator:
    """Orchestrates the end-to-end mocked Phases 12-16 read-only audit workflow."""

    def __init__(
        self,
        *,
        output_root: Path = DEFAULT_ORCHESTRATION_ROOT,
        bundle_manager: ArtifactBundleManager | None = None,
        oidc_verifier: OIDCVerifier,
        audit_log: SignedAuditLog,
        neon_transport: NeonHTTPTransport,
        pg_connection_factory: Callable[[str], Any],
        dbt_command_runner: Callable[[list[str]], int],
        dbt_project_dir: Path = REPO_ROOT / "analytics" / "dbt",
        baseline_dir: Path = DEFAULT_BASELINE_DIR,
        expected_database: str = "driftmedic_dev",
        expected_pg_role: str = "sandbox_ro",
        max_plan_age_hours: int = 168,
    ) -> None:
        self.output_root = Path(output_root)
        self.bundle_manager = bundle_manager or ArtifactBundleManager(
            sandbox_root=self.output_root / "sandbox"
        )
        self.oidc_verifier = oidc_verifier
        self.audit_log = audit_log
        self.neon_client = NeonBranchClient(transport=neon_transport)
        self.pg_connection_factory = pg_connection_factory
        self.dbt_adapter = DbtReadOnlyAdapter(command_runner=dbt_command_runner)
        self.dbt_project_dir = Path(dbt_project_dir)
        self.baseline_dir = Path(baseline_dir)
        self.expected_database = expected_database
        self.expected_pg_role = expected_pg_role
        self.max_plan_age_hours = max_plan_age_hours

    def _run_dir(self, run_id: str) -> Path:
        return self.output_root / run_id

    def _save_run(self, run: ExecutionRun) -> tuple[Path, Path]:
        rdir = self._run_dir(run.run_id)
        rdir.mkdir(parents=True, exist_ok=True)
        run_path = rdir / "execution_run.json"
        manifest_path = rdir / "execution_manifest.json"
        write_deterministic_json(run_path, run.to_dict())

        manifest = ExecutionRunManifest(
            run_id=run.run_id,
            idempotency_key=run.idempotency_key,
            status=run.status.value,
            bundle_id=run.bundle_id,
            action_id=run.action_id,
            monitor_id=run.monitor_id,
            dataset_fingerprint=run.dataset_fingerprint,
            calibration_fingerprint=run.calibration_fingerprint,
            audit_log_path=str(self.audit_log.path.resolve()),
            audit_event_count=len(run.steps),
            mocked_only=True,
            flags=get_execution_flags(),
            created_at_utc=_utc_now(),
            disclosure=(
                "OFFLINE MOCKED ORCHESTRATION ONLY: Neon branch provisioning, PostgreSQL "
                "connections, dbt execution, and OIDC tokens were mocked. Zero live "
                "infrastructure or data mutations occurred."
            ),
        )
        write_deterministic_json(manifest_path, manifest.to_dict())
        return run_path.resolve(), manifest_path.resolve()

    def run_mocked(
        self,
        context: ExecutionContext,
        *,
        run_id: str | None = None,
        now_utc: datetime | None = None,
    ) -> tuple[ExecutionRun, Path, Path]:
        flags = assert_all_live_flags_disabled()

        # Quick pre-idempotency check if bundle already exists
        bundle_preview = self.bundle_manager.verify_bundle(Path(context.bundle_path))
        idem_key = compute_run_idempotency_key(
            bundle_id=bundle_preview.bundle_id,
            recommendation_id=context.recommendation_id,
        )
        resolved_run_id = run_id or f"run_{idem_key[:14]}"

        existing_run_path = self._run_dir(resolved_run_id) / "execution_run.json"
        if existing_run_path.is_file():
            raise OrchestrationError(
                f"Duplicate orchestration run blocked (idempotency_key={idem_key[:14]}): "
                f"run '{resolved_run_id}' already exists."
            )

        # Initialize run record
        run = ExecutionRun(
            run_id=resolved_run_id,
            idempotency_key=idem_key,
            status=ExecutionRunStatus.CREATED,
            action_id="",
            monitor_id="",
            bundle_id=bundle_preview.bundle_id,
            dataset_fingerprint=bundle_preview.dataset_fingerprint,
            calibration_fingerprint=bundle_preview.calibration_fingerprint,
            flags=flags,
            mocked_only=True,
        )
        branch: NeonBranchRecord | None = None
        branch_deleted = False

        try:
            # 1. Preflight (bundles, schema, plan TTL, OIDC, SoD, query catalogue, dbt static check)
            pf = run_preflight_checks(
                bundle_path=Path(context.bundle_path),
                recommendation_id=context.recommendation_id,
                bundle_manager=self.bundle_manager,
                oidc_verifier=self.oidc_verifier,
                submitter_token=context.submitter_token,
                approver_token=context.approver_token,
                executor_token=context.executor_token,
                dbt_project_dir=self.dbt_project_dir,
                max_plan_age_hours=self.max_plan_age_hours,
                now_utc=now_utc,
            )
            rec = pf["recommendation"]
            p_sub = pf["submitter"]
            p_app = pf["approver"]
            p_exe = pf["executor"]
            tpl = pf["query_template"]

            run.action_id = rec.action_id
            run.monitor_id = rec.monitor_id
            run.submitter_identity = p_sub.identity_key
            run.approver_identity = p_app.identity_key
            run.executor_identity = p_exe.identity_key

            _transition(
                run,
                ExecutionRunStatus.PREFLIGHT_PASSED,
                actor=p_exe.identity_key,
                reason="All Phase 17 preflight checks passed (all live flags False).",
                audit_log=self.audit_log,
            )
            _transition(
                run,
                ExecutionRunStatus.ARTIFACTS_VERIFIED,
                actor="system:bundle_verifier",
                reason=f"Verified Phase 12-14 bundle '{bundle_preview.bundle_id}' SHA-256 checksums.",
                audit_log=self.audit_log,
            )
            _transition(
                run,
                ExecutionRunStatus.IDENTITY_VERIFIED,
                actor=p_exe.identity_key,
                reason="Verified RS256 OIDC tokens for submitter, approver, and executor.",
                audit_log=self.audit_log,
            )
            _transition(
                run,
                ExecutionRunStatus.APPROVAL_VERIFIED,
                actor=p_app.identity_key,
                reason="Authenticated SoD and role-based approval verified.",
                audit_log=self.audit_log,
            )

            # 2. Mock disposable Neon child-branch provisioning
            branch = self.neon_client.create_disposable_branch(
                run_id=resolved_run_id,
                now_utc=now_utc,
            )
            _transition(
                run,
                ExecutionRunStatus.SANDBOX_PREPARED,
                actor="mock:neon_branch_client",
                reason=f"Provisioned mock disposable branch '{branch.branch_id}' from dev parent.",
                audit_log=self.audit_log,
                details={"mock_branch_id": branch.branch_id, "parent_branch_id": branch.parent_branch_id},
            )

            # 3. Mock read-only PostgreSQL + allowlisted dbt test execution
            _transition(
                run,
                ExecutionRunStatus.MOCK_AUDIT_RUNNING,
                actor="mock:readonly_executors",
                reason=f"Running fixed read-only query '{tpl.template_id}' and dbt test '{tpl.dbt_selector}'.",
                audit_log=self.audit_log,
            )
            pg = ReadOnlyPostgresAdapter(
                branch=branch,
                branch_client=self.neon_client,
                expected_database=self.expected_database,
                expected_role=self.expected_pg_role,
                connection_factory=self.pg_connection_factory,
            )
            params = default_params_for_action(rec.action_id)
            rows = pg.execute_readonly(tpl.sql, params)
            dbt_rc = self.dbt_adapter.run(
                subcommand="test",
                selectors=[tpl.dbt_selector],
                target="sandbox",
                shell=False,
            )
            if dbt_rc != 0:
                raise OrchestrationError(f"Mocked dbt validation test exited with code {dbt_rc}.")

            _transition(
                run,
                ExecutionRunStatus.POST_VALIDATION_PASSED,
                actor="system:post_validator",
                reason="Mocked read-only query and dbt DQ validation passed; zero data modified.",
                audit_log=self.audit_log,
                details={"query_row_count": len(rows), "dbt_exit_code": dbt_rc},
            )

            # 4. Safe cleanup of verified mock disposable branch
            try:
                branch_deleted = self.neon_client.delete_disposable_branch(
                    branch, expected_run_id=resolved_run_id
                )
                _transition(
                    run,
                    ExecutionRunStatus.CLEANUP_COMPLETED,
                    actor="mock:neon_branch_client",
                    reason=f"Deleted verified mock branch '{branch.branch_id}'.",
                    audit_log=self.audit_log,
                )
            except Exception as cleanup_exc:
                run.failure = ExecutionFailure(
                    stage="CLEANUP",
                    error_type=type(cleanup_exc).__name__,
                    message=str(cleanup_exc),
                    timestamp_utc=_utc_now(),
                )
                _transition(
                    run,
                    ExecutionRunStatus.CLEANUP_FAILED,
                    actor="mock:neon_branch_client",
                    reason=f"Cleanup failed; branch preserved for manual inspection: {cleanup_exc}",
                    audit_log=self.audit_log,
                )

            run.receipt = ExecutionReceipt(
                run_id=resolved_run_id,
                idempotency_key=idem_key,
                bundle_id=bundle_preview.bundle_id,
                action_id=rec.action_id,
                monitor_id=rec.monitor_id,
                query_template_id=tpl.template_id,
                dbt_selector=tpl.dbt_selector,
                mock_branch_id=branch.branch_id if branch else None,
                mock_branch_deleted=branch_deleted,
                query_row_count=len(rows),
                dbt_exit_code=dbt_rc,
            )
            run.verification = ExecutionVerification(
                bundle_verified=True,
                identity_verified=True,
                sod_verified=True,
                branch_target_verified=True,
                readonly_tx_verified=True,
                dbt_project_readonly_safe=True,
                post_audit_dq_passed=True,
                data_modified=False,
                baseline_unchanged=True,
                anomaly_corrected=False,
            )
            _transition(
                run,
                ExecutionRunStatus.AUDIT_CLOSED,
                actor="system:signed_audit_log",
                reason="Mocked orchestration audit closed and signed.",
                audit_log=self.audit_log,
            )
        except Exception as exc:
            run.failure = ExecutionFailure(
                stage=run.status.value,
                error_type=type(exc).__name__,
                message=str(exc),
                timestamp_utc=_utc_now(),
            )
            if branch is not None and not branch_deleted:
                try:
                    self.neon_client.delete_disposable_branch(
                        branch, expected_run_id=resolved_run_id
                    )
                except Exception:
                    pass
            target_fail = (
                ExecutionRunStatus.SECURITY_BLOCKED
                if "SECURITY_BLOCKED" in str(exc) or "Identity/SoD" in str(exc)
                else ExecutionRunStatus.FAILED
            )
            if target_fail in ALLOWED_RUN_TRANSITIONS.get(run.status, frozenset()):
                _transition(
                    run,
                    target_fail,
                    actor="system:orchestrator",
                    reason=str(exc),
                    audit_log=self.audit_log,
                )
            self._save_run(run)
            raise

        run_path, manifest_path = self._save_run(run)
        return run, run_path, manifest_path

    def list_runs(self) -> list[dict[str, Any]]:
        if not self.output_root.is_dir():
            return []
        items: list[dict[str, Any]] = []
        for p in sorted(self.output_root.glob("*/execution_run.json")):
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                continue
            items.append(
                {
                    "run_id": data.get("run_id"),
                    "status": data.get("status"),
                    "action_id": data.get("action_id"),
                    "mocked_only": data.get("mocked_only"),
                    "path": str(p.resolve()),
                }
            )
        return items

    def load_run(self, run_id_or_path: str | Path) -> dict[str, Any]:
        p = Path(run_id_or_path)
        if not p.is_file():
            p = self._run_dir(str(run_id_or_path)) / "execution_run.json"
        if not p.is_file():
            raise OrchestrationError(f"Execution run not found: '{run_id_or_path}'.")
        return json.loads(p.read_text(encoding="utf-8"))

    @staticmethod
    def compare_runs(r1: dict[str, Any], r2: dict[str, Any]) -> dict[str, Any]:
        checks = {
            "same_bundle_id": r1.get("bundle_id") == r2.get("bundle_id"),
            "same_action_id": r1.get("action_id") == r2.get("action_id"),
            "same_status": r1.get("status") == r2.get("status"),
            "same_dataset_fingerprint": r1.get("dataset_fingerprint") == r2.get("dataset_fingerprint"),
            "same_flags": r1.get("flags") == r2.get("flags"),
        }
        return {
            "run_id_1": r1.get("run_id"),
            "run_id_2": r2.get("run_id"),
            "equivalent": all(checks.values()),
            "checks": checks,
        }

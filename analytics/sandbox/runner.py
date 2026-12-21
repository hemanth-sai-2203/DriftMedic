"""Offline sandbox runner orchestrating bundle verification, SoD, and read-only audits."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from analytics.fault_injection.isolation import DEFAULT_BASELINE_DIR
from analytics.fault_injection.manifests import write_deterministic_json
from analytics.remediation.models import ACTION_EXECUTION_ENABLED, Recommendation
from analytics.remediation.reports import RemediationReportManager
from analytics.sandbox.adapters.offline_fixture import OfflineFixtureSandboxAdapter
from analytics.sandbox.artifacts import DEFAULT_SANDBOX_ROOT, ArtifactBundleManager
from analytics.sandbox.models import (
    SANDBOX_IDENTITY_DISCLAIMER,
    SANDBOX_LIVE_EXECUTION_ENABLED,
    SandboxError,
    SandboxPolicyConfig,
    SandboxRunResult,
    SandboxStatus,
)
from analytics.sandbox.policy import SandboxPolicyEnforcer


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _find_rec(recs: list[Recommendation], rec_id: str) -> Recommendation:
    for r in recs:
        if r.recommendation_id == rec_id:
            return r
    raise SandboxError(f"Recommendation '{rec_id}' not found in remediation plan.")


def compute_idempotency_key(
    *,
    bundle_id: str,
    plan_id: str,
    recommendation_id: str,
    adapter_name: str,
) -> str:
    payload = f"{bundle_id}:{plan_id}:{recommendation_id}:{adapter_name}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class OfflineSandboxRunner:
    """Runs strictly offline, non-mutating sandbox verification over verified bundles."""

    def __init__(
        self,
        *,
        sandbox_root: Path = DEFAULT_SANDBOX_ROOT,
        baseline_dir: Path = DEFAULT_BASELINE_DIR,
        policy_config: SandboxPolicyConfig | None = None,
        adapter: OfflineFixtureSandboxAdapter | None = None,
    ) -> None:
        self.sandbox_root = Path(sandbox_root)
        self.bundles = ArtifactBundleManager(sandbox_root=self.sandbox_root)
        self.policy = SandboxPolicyEnforcer(policy_config)
        self.adapter = adapter or OfflineFixtureSandboxAdapter(baseline_dir=baseline_dir)

    def run_verification(
        self,
        *,
        bundle_path: Path,
        recommendation_id: str,
        executor_id: str,
        sandbox_run_id: str | None = None,
        cleanup_on_success: bool = False,
        now_utc: datetime | None = None,
    ) -> tuple[SandboxRunResult, Path]:
        self.policy.assert_execution_flags_safe()

        # 1. Verify upstream artifact bundle SHA-256 checksums
        bundle = self.bundles.verify_bundle(bundle_path)

        # 2. Load Phase 14 plan referenced by bundle
        plan = RemediationReportManager().load_plan_object(bundle.remediation_plan_ref.path)
        rec = _find_rec(plan.recommendations, recommendation_id)

        # 3. Enforce policy, roles, TTL, and distinct submitter/approver/executor SoD
        identities = self.policy.check_readiness(
            rec=rec,
            executor_id=executor_id,
            plan_completed_at_utc=plan.completed_at_utc,
            now_utc=now_utc,
        )

        # 4. Deterministic idempotency key and run ID
        idem_key = compute_idempotency_key(
            bundle_id=bundle.bundle_id,
            plan_id=plan.plan_id,
            recommendation_id=rec.recommendation_id,
            adapter_name=self.adapter.adapter_name,
        )
        run_id = sandbox_run_id or f"sbx_{idem_key[:14]}"

        audit_events: list[dict[str, Any]] = [
            {
                "event": SandboxStatus.SANDBOX_QUEUED.value,
                "actor": identities["executor_id"],
                "timestamp_utc": _utc_now(),
                "bundle_id": bundle.bundle_id,
                "idempotency_key": idem_key,
            }
        ]

        # 5. Prepare isolated ownership-marked workspace
        ws = self.adapter.prepare_workspace(
            workspace_root=self.sandbox_root,
            sandbox_run_id=run_id,
        )

        try:
            audit_events.append(
                {
                    "event": SandboxStatus.SANDBOX_RUNNING.value,
                    "actor": self.adapter.adapter_name,
                    "timestamp_utc": _utc_now(),
                    "workspace_dir": str(ws),
                }
            )
            pre_state = self.adapter.snapshot_pre_state(workspace_dir=ws, rec=rec)
            audit_output = self.adapter.execute_audit(
                workspace_dir=ws, rec=rec, pre_state=pre_state
            )

            audit_events.append(
                {
                    "event": SandboxStatus.POST_EXECUTION_VALIDATION.value,
                    "actor": self.adapter.adapter_name,
                    "timestamp_utc": _utc_now(),
                }
            )
            delta = self.adapter.verify_post_state(
                workspace_dir=ws,
                rec=rec,
                pre_state=pre_state,
                audit_output=audit_output,
            )
            final_status = (
                SandboxStatus.SANDBOX_VERIFIED
                if delta.baseline_unchanged
                and not delta.data_modified
                and delta.decimal_precision_verified is not False
                else SandboxStatus.SANDBOX_FAILED
            )
        except Exception as exc:
            audit_events.append(
                {
                    "event": SandboxStatus.SANDBOX_ROLLED_BACK.value,
                    "actor": self.adapter.adapter_name,
                    "timestamp_utc": _utc_now(),
                    "error": str(exc),
                }
            )
            self.adapter.cleanup_workspace(ws)
            raise

        audit_events.append(
            {
                "event": final_status.value,
                "actor": identities["executor_id"],
                "timestamp_utc": _utc_now(),
                "data_modified": delta.data_modified,
                "baseline_unchanged": delta.baseline_unchanged,
            }
        )

        result = SandboxRunResult(
            sandbox_run_id=run_id,
            bundle_id=bundle.bundle_id,
            plan_id=plan.plan_id,
            recommendation_id=rec.recommendation_id,
            action_id=rec.action_id,
            monitor_id=rec.monitor_id,
            adapter_name=self.adapter.adapter_name,
            status=final_status,
            submitter_id=identities["submitter_id"],
            approver_id=identities["approver_id"],
            executor_id=identities["executor_id"],
            approver_role=identities["approver_role"],
            idempotency_key=idem_key,
            workspace_dir=str(ws),
            data_modified=False,
            live_execution_enabled=SANDBOX_LIVE_EXECUTION_ENABLED,
            action_execution_enabled=ACTION_EXECUTION_ENABLED,
            validation_delta=delta,
            audit_events=audit_events,
            identity_disclaimer=SANDBOX_IDENTITY_DISCLAIMER,
        )

        result_path = self.sandbox_root / run_id / "sandbox_result.json"
        write_deterministic_json(result_path, result.to_dict())

        if cleanup_on_success:
            self.adapter.cleanup_workspace(ws)

        return result, result_path.resolve()

    def list_runs(self) -> list[dict[str, Any]]:
        if not self.sandbox_root.is_dir():
            return []
        items: list[dict[str, Any]] = []
        for p in sorted(self.sandbox_root.glob("*/sandbox_result.json")):
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                continue
            items.append(
                {
                    "sandbox_run_id": data.get("sandbox_run_id"),
                    "action_id": data.get("action_id"),
                    "status": data.get("status"),
                    "data_modified": data.get("data_modified"),
                    "path": str(p.resolve()),
                }
            )
        return items

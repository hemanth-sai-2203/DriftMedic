"""Phase 17 tests: Unified mocked execution orchestration across Phases 12-16."""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from analytics.execution.audit_log import SignedAuditLog
from analytics.execution.auth import (
    OIDCConfig,
    OIDCVerifier,
    rsa_public_key_to_jwk,
    sign_test_rs256_jwt,
)
from analytics.execution.cli import main as exec_cli
from analytics.execution.orchestrator import UnifiedExecutionOrchestrator
from analytics.execution.query_catalogue import (
    QUERY_CATALOGUE,
    QueryCatalogueError,
    get_query_template,
)
from analytics.execution.run_models import (
    ExecutionContext,
    ExecutionRunStatus,
    OrchestrationError,
    get_execution_flags,
)
from analytics.fault_injection.isolation import EXPECTED_NEON_PROJECT_ID
from analytics.remediation.dry_run import execute_dry_run
from analytics.remediation.models import ActionStatus
from analytics.remediation.recommender import RemediationRecommender
from analytics.remediation.reports import RemediationReportManager
from analytics.remediation.workflow import apply_approval, transition_status
from analytics.root_cause.analyzer import RootCauseAnalyzer
from analytics.sandbox.artifacts import ArtifactBundleManager

DS_FP = "e5892c00fed3c3e22c274aa05cbc35096e368e2ce28cef984815fe5dde96ced1"
HMAC_KEY = b"driftmedic-p17-test-hmac-key-0001"


class _MockNeonTransport:
    def __init__(self, *, fail_delete: bool = False) -> None:
        self.calls: list[tuple[str, str]] = []
        self.fail_delete = fail_delete

    def request(self, method: str, path: str, *, json_body: dict[str, Any] | None = None) -> dict[str, Any]:
        self.calls.append((method, path))
        if method == "POST":
            body = (json_body or {})["branch"]
            return {
                "branch": {
                    "project_id": EXPECTED_NEON_PROJECT_ID,
                    "id": "br-sbx-p17-001",
                    "name": body["name"],
                    "parent_id": body["parent_id"],
                    "default": False,
                    "endpoint_host": "ep-sbx-p17.example.internal",
                }
            }
        if method == "DELETE" and self.fail_delete:
            raise RuntimeError("Simulated Neon DELETE timeout")
        return {"deleted": True}


class _MockCursor:
    def __init__(self) -> None:
        self.last_sql = ""

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, sql: str, params=None) -> None:
        self.last_sql = sql

    def fetchone(self):
        if "pg_roles" in self.last_sql:
            return (False, False, False)
        return ("driftmedic_dev", "sandbox_ro")

    def fetchall(self):
        return [("2011-10-12", 100)]


class _MockConn:
    def cursor(self):
        return _MockCursor()

    def rollback(self):
        pass

    def close(self):
        pass


@pytest.fixture(scope="module")
def oidc_env():
    priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = rsa_public_key_to_jwk(priv.public_key(), kid="p17-kid")
    cfg = OIDCConfig(issuer="https://idp.p17.test", audience="driftmedic-p17")
    verifier = OIDCVerifier(cfg, {"keys": [jwk]})

    def mint(sub: str, roles: list[str], *, offset_s: int = 3600) -> str:
        exp = int((datetime.now(timezone.utc) + timedelta(seconds=offset_s)).timestamp())
        return sign_test_rs256_jwt(
            private_key=priv,
            kid="p17-kid",
            claims={"sub": sub, "iss": "https://idp.p17.test", "aud": "driftmedic-p17", "roles": roles, "exp": exp},
        )

    return verifier, mint


def _build_chain(tmp_path: Path, monitor_id: str):
    p12_data = {
        "evaluation_id": f"eval_{monitor_id}",
        "dataset_fingerprint": DS_FP,
        "calibration_fingerprint": "cal_p17",
        "ruleset_or_detector_version": "1.0.0",
        "started_at_utc": "2026-12-21T00:00:00+00:00",
        "completed_at_utc": "2026-12-21T00:00:01+00:00",
        "overall_status": "ANOMALY",
        "monitor_results": [],
        "anomalies": [
            {
                "anomaly_id": f"anom_{monitor_id}",
                "monitor_id": monitor_id,
                "metric_name": "test_metric",
                "status": "ANOMALY",
                "severity": "CRITICAL" if monitor_id.startswith("M3") else "WARNING",
                "observed_value": 1.0,
                "baseline_value": 0.1,
                "score": 1.0,
                "threshold": 0.25,
                "evidence": {"psi": 1.0},
            }
        ],
        "insufficient_data": [],
        "informational_results": [],
        "evidence_artifacts": [],
    }
    p12_path = tmp_path / monitor_id / "p12.json"
    p12_path.parent.mkdir(parents=True, exist_ok=True)
    p12_path.write_text(json.dumps(p12_data, indent=2), encoding="utf-8")

    _, p13_path, _ = RootCauseAnalyzer(output_root=tmp_path / monitor_id / "rca").analyze_dict(
        p12_data, investigation_id=f"rca_{monitor_id}"
    )
    plan = RemediationRecommender().recommend_from_investigation(
        p13_path, plan_id=f"plan_{monitor_id}"
    )
    rec = plan.recommendations[0]
    transition_status(rec, ActionStatus.PENDING_APPROVAL, actor="sub-1", reason="Submit.")
    apply_approval(rec, approver_id="app-1", approver_role="senior_data_engineer", decision="APPROVED", reason="OK.")
    execute_dry_run(rec)
    transition_status(rec, ActionStatus.READY_FOR_EXECUTION, actor="app-1", reason="Ready.")

    p14_path, _ = RemediationReportManager(output_root=tmp_path / monitor_id / "plans").save_plan(plan)
    bm = ArtifactBundleManager(sandbox_root=tmp_path / "sbx")
    bundle, bundle_path = bm.create_bundle(
        evaluation_path=p12_path, investigation_path=p13_path, remediation_plan_path=p14_path
    )
    return bm, bundle, p12_path, p13_path, p14_path, bundle_path, rec.recommendation_id


def test_all_live_execution_flags_disabled() -> None:
    flags = get_execution_flags()
    assert len(flags) == 6
    assert all(v is False for v in flags.values())


def test_query_catalogue_all_five_actions_readonly() -> None:
    assert len(QUERY_CATALOGUE) == 5
    for action_id, tpl in QUERY_CATALOGUE.items():
        assert tpl.read_only is True
        assert get_query_template(action_id).template_id == tpl.template_id
    with pytest.raises(QueryCatalogueError):
        get_query_template("ACT_UNKNOWN")


@pytest.mark.parametrize(
    "monitor_id",
    [
        "M1_INVOICE_REVENUE_DISTRIBUTION",
        "M2_QUANTITY_DISTRIBUTION",
        "M3_UNIT_PRICE_DISTRIBUTION",
        "M4_WEEKDAY_ROBUST_KPI",
        "M5_CUSTOMER_ID_NULL_RATE",
    ],
)
def test_end_to_end_mocked_orchestration_all_monitors(tmp_path: Path, oidc_env, monitor_id: str) -> None:
    verifier, mint = oidc_env
    bm, _, p12, p13, p14, bp, rec_id = _build_chain(tmp_path, monitor_id)
    audit_path = tmp_path / monitor_id / "audit.jsonl"
    audit = SignedAuditLog(audit_path, hmac_key=HMAC_KEY)
    transport = _MockNeonTransport()
    dbt_cmds: list[list[str]] = []

    orch = UnifiedExecutionOrchestrator(
        output_root=tmp_path / "runs",
        bundle_manager=bm,
        oidc_verifier=verifier,
        audit_log=audit,
        neon_transport=transport,
        pg_connection_factory=lambda _h: _MockConn(),
        dbt_command_runner=lambda cmd: (dbt_cmds.append(cmd) or 0),
    )
    ctx = ExecutionContext(
        evaluation_path=str(p12),
        investigation_path=str(p13),
        remediation_plan_path=str(p14),
        bundle_path=str(bp),
        recommendation_id=rec_id,
        submitter_token=mint("sub-u", ["data_engineer"]),
        approver_token=mint("app-u", ["senior_data_engineer"]),
        executor_token=mint("exe-u", ["executor"]),
    )
    run, run_path, manifest_path = orch.run_mocked(ctx)
    assert run.status == ExecutionRunStatus.AUDIT_CLOSED
    assert run.mocked_only is True
    assert run.receipt is not None and run.receipt.mock_branch_deleted is True
    assert run.verification is not None
    assert run.verification.data_modified is False
    assert run.verification.anomaly_corrected is False
    assert audit.verify_all() == len(run.steps)
    assert [c[0] for c in transport.calls] == ["POST", "DELETE"]
    assert run_path.is_file() and manifest_path.is_file()
    assert "--no-store-failures" in dbt_cmds[0]

    # Duplicate run request must be blocked (idempotency)
    with pytest.raises(OrchestrationError, match="Duplicate orchestration run blocked"):
        orch.run_mocked(ctx)


def test_failure_paths_and_cleanup_failure_preserve_audit(tmp_path: Path, oidc_env) -> None:
    verifier, mint = oidc_env
    bm, _, p12, p13, p14, bp, rec_id = _build_chain(tmp_path, "M4_WEEKDAY_ROBUST_KPI")

    # Self-approval blocked
    audit_sod = SignedAuditLog(tmp_path / "audit_sod.jsonl", hmac_key=HMAC_KEY)
    orch_sod = UnifiedExecutionOrchestrator(
        output_root=tmp_path / "runs_sod",
        bundle_manager=bm,
        oidc_verifier=verifier,
        audit_log=audit_sod,
        neon_transport=_MockNeonTransport(),
        pg_connection_factory=lambda _h: _MockConn(),
        dbt_command_runner=lambda _c: 0,
    )
    ctx_self = ExecutionContext(
        evaluation_path=str(p12),
        investigation_path=str(p13),
        remediation_plan_path=str(p14),
        bundle_path=str(bp),
        recommendation_id=rec_id,
        submitter_token=mint("same-u", ["data_engineer"]),
        approver_token=mint("same-u", ["senior_data_engineer"]),
        executor_token=mint("exe-u", ["executor"]),
    )
    with pytest.raises(OrchestrationError, match="Separation-of-duties"):
        orch_sod.run_mocked(ctx_self)
    assert audit_sod.verify_all() >= 1

    # Branch cleanup failure preserves CLEANUP_FAILED evidence and closes audit
    audit_cl = SignedAuditLog(tmp_path / "audit_cl.jsonl", hmac_key=HMAC_KEY)
    orch_cl = UnifiedExecutionOrchestrator(
        output_root=tmp_path / "runs_cl",
        bundle_manager=bm,
        oidc_verifier=verifier,
        audit_log=audit_cl,
        neon_transport=_MockNeonTransport(fail_delete=True),
        pg_connection_factory=lambda _h: _MockConn(),
        dbt_command_runner=lambda _c: 0,
    )
    ctx_ok = ExecutionContext(
        evaluation_path=str(p12),
        investigation_path=str(p13),
        remediation_plan_path=str(p14),
        bundle_path=str(bp),
        recommendation_id=rec_id,
        submitter_token=mint("sub-u", ["data_engineer"]),
        approver_token=mint("app-u", ["senior_data_engineer"]),
        executor_token=mint("exe-u", ["executor"]),
    )
    run_cl, _, _ = orch_cl.run_mocked(ctx_ok)
    assert run_cl.receipt is not None and run_cl.receipt.mock_branch_deleted is False
    assert any(s.to_status == "CLEANUP_FAILED" for s in run_cl.steps)
    assert audit_cl.verify_all() == len(run_cl.steps)


def test_execution_cli_commands(tmp_path: Path, oidc_env, monkeypatch, capsys) -> None:
    verifier, mint = oidc_env
    bm, _, p12, p13, p14, bp, rec_id = _build_chain(tmp_path, "M1_INVOICE_REVENUE_DISTRIBUTION")
    audit_path = tmp_path / "cli_audit.jsonl"
    runs_root = tmp_path / "cli_runs"

    orch = UnifiedExecutionOrchestrator(
        output_root=runs_root,
        bundle_manager=bm,
        oidc_verifier=verifier,
        audit_log=SignedAuditLog(audit_path, hmac_key=HMAC_KEY),
        neon_transport=_MockNeonTransport(),
        pg_connection_factory=lambda _h: _MockConn(),
        dbt_command_runner=lambda _c: 0,
    )
    run, _, _ = orch.run_mocked(
        ExecutionContext(
            evaluation_path=str(p12),
            investigation_path=str(p13),
            remediation_plan_path=str(p14),
            bundle_path=str(bp),
            recommendation_id=rec_id,
            submitter_token=mint("sub-u", ["data_engineer"]),
            approver_token=mint("app-u", ["senior_data_engineer"]),
            executor_token=mint("exe-u", ["executor"]),
        )
    )

    assert exec_cli(["--output-root", str(runs_root), "preflight"]) == 0
    assert json.loads(capsys.readouterr().out)["preflight_ok"] is True

    assert exec_cli(["--output-root", str(runs_root), "list-runs"]) == 0
    assert len(json.loads(capsys.readouterr().out)) == 1

    assert exec_cli(["--output-root", str(runs_root), "verify-run", run.run_id]) == 0
    assert json.loads(capsys.readouterr().out)["verified"] is True

    monkeypatch.setenv("DRIFTMEDIC_AUDIT_HMAC_KEY", HMAC_KEY.decode("utf-8"))
    assert exec_cli(["--output-root", str(runs_root), "validate-audit", str(audit_path)]) == 0
    assert json.loads(capsys.readouterr().out)["valid"] is True

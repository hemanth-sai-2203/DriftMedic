"""Phase 18 initial-release smoke tests filling cross-phase replay & manifest gaps."""

from __future__ import annotations

import json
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
from analytics.execution.orchestrator import UnifiedExecutionOrchestrator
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
HMAC_KEY = b"driftmedic-p18-smoke-hmac-key-001"


class _MockTransport:
    def request(self, method: str, path: str, *, json_body: dict[str, Any] | None = None) -> dict[str, Any]:
        if method == "POST":
            b = (json_body or {})["branch"]
            return {
                "branch": {
                    "project_id": EXPECTED_NEON_PROJECT_ID,
                    "id": "br-sbx-p18-001",
                    "name": b["name"],
                    "parent_id": b["parent_id"],
                    "default": False,
                    "endpoint_host": "ep-sbx-p18.example.internal",
                }
            }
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
        return [("2011-10-12", 1)]


class _MockConn:
    def cursor(self):
        return _MockCursor()

    def rollback(self):
        pass

    def close(self):
        pass


def _make_chain(tmp_path: Path):
    p12_data = {
        "evaluation_id": "eval_p18_smoke",
        "dataset_fingerprint": DS_FP,
        "calibration_fingerprint": "cal_p18",
        "ruleset_or_detector_version": "1.0.0",
        "started_at_utc": "2026-12-21T00:00:00+00:00",
        "completed_at_utc": "2026-12-21T00:00:01+00:00",
        "overall_status": "ANOMALY",
        "monitor_results": [],
        "anomalies": [
            {
                "anomaly_id": "anom_p18",
                "monitor_id": "M3_UNIT_PRICE_DISTRIBUTION",
                "metric_name": "unit_price_psi",
                "status": "ANOMALY",
                "severity": "CRITICAL",
                "observed_value": 1.15,
                "baseline_value": 0.04,
                "score": 1.15,
                "threshold": 0.25,
                "evidence": {"psi": 1.15},
            }
        ],
        "insufficient_data": [],
        "informational_results": [],
        "evidence_artifacts": [],
    }
    p12 = tmp_path / "p12.json"
    p12.write_text(json.dumps(p12_data, indent=2), encoding="utf-8")
    _, p13, _ = RootCauseAnalyzer(output_root=tmp_path / "rca").analyze_dict(
        p12_data, investigation_id="rca_p18_smoke"
    )
    plan = RemediationRecommender().recommend_from_investigation(p13, plan_id="plan_p18_smoke")
    rec = plan.recommendations[0]
    transition_status(rec, ActionStatus.PENDING_APPROVAL, actor="sub-1", reason="Submit.")
    apply_approval(rec, approver_id="app-1", approver_role="senior_data_engineer", decision="APPROVED", reason="OK.")
    execute_dry_run(rec)
    transition_status(rec, ActionStatus.READY_FOR_EXECUTION, actor="app-1", reason="Ready.")
    p14, _ = RemediationReportManager(output_root=tmp_path / "plans").save_plan(plan)
    bm = ArtifactBundleManager(sandbox_root=tmp_path / "sbx")
    _, bp = bm.create_bundle(evaluation_path=p12, investigation_path=p13, remediation_plan_path=p14)
    return bm, p12, p13, p14, bp, rec.recommendation_id


def _oidc_verifier_and_minter():
    priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = rsa_public_key_to_jwk(priv.public_key(), kid="p18-kid")
    verifier = OIDCVerifier(
        OIDCConfig(issuer="https://idp.p18.test", audience="driftmedic-p18"),
        {"keys": [jwk]},
    )

    def mint(sub: str, roles: list[str]) -> str:
        exp = int((datetime.now(timezone.utc) + timedelta(hours=1)).timestamp())
        return sign_test_rs256_jwt(
            private_key=priv,
            kid="p18-kid",
            claims={"sub": sub, "iss": "https://idp.p18.test", "aud": "driftmedic-p18", "roles": roles, "exp": exp},
        )

    return verifier, mint


def test_release_manifest_disclosure_and_determinism(tmp_path: Path) -> None:
    bm, p12, p13, p14, bp, rec_id = _make_chain(tmp_path)
    verifier, mint = _oidc_verifier_and_minter()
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

    def _run(root: Path, audit_path: Path):
        audit = SignedAuditLog(audit_path, hmac_key=HMAC_KEY)
        orch = UnifiedExecutionOrchestrator(
            output_root=root,
            bundle_manager=bm,
            oidc_verifier=verifier,
            audit_log=audit,
            neon_transport=_MockTransport(),
            pg_connection_factory=lambda _h: _MockConn(),
            dbt_command_runner=lambda _c: 0,
        )
        run, rp, mp = orch.run_mocked(ctx)
        assert audit.verify_all() == len(run.steps)
        return run, rp, mp

    run1, _, mp1 = _run(tmp_path / "r1", tmp_path / "a1.jsonl")
    run2, _, _ = _run(tmp_path / "r2", tmp_path / "a2.jsonl")

    assert run1.status == ExecutionRunStatus.AUDIT_CLOSED
    cmp = UnifiedExecutionOrchestrator.compare_runs(run1.to_dict(), run2.to_dict())
    assert cmp["equivalent"] is True

    manifest = json.loads(mp1.read_text(encoding="utf-8"))
    assert manifest["mocked_only"] is True
    assert manifest["flags"] == get_execution_flags()
    assert all(v is False for v in manifest["flags"].values())
    assert "OFFLINE MOCKED ORCHESTRATION ONLY" in manifest["disclosure"]


def test_release_blocks_expired_plan_and_tampered_bundle(tmp_path: Path) -> None:
    bm, p12, p13, p14, bp, rec_id = _make_chain(tmp_path)
    verifier, mint = _oidc_verifier_and_minter()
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

    # Expired approval window blocked
    audit_exp = SignedAuditLog(tmp_path / "a_exp.jsonl", hmac_key=HMAC_KEY)
    orch_exp = UnifiedExecutionOrchestrator(
        output_root=tmp_path / "r_exp",
        bundle_manager=bm,
        oidc_verifier=verifier,
        audit_log=audit_exp,
        neon_transport=_MockTransport(),
        pg_connection_factory=lambda _h: _MockConn(),
        dbt_command_runner=lambda _c: 0,
        max_plan_age_hours=1,
    )
    future = datetime.now(timezone.utc) + timedelta(hours=10)
    with pytest.raises(OrchestrationError, match="expired"):
        orch_exp.run_mocked(ctx, now_utc=future)

    # Tampered upstream file blocked by bundle checksum
    p12.write_text(p12.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    with pytest.raises(Exception, match="Checksum mismatch"):
        orch_exp.run_mocked(ctx)

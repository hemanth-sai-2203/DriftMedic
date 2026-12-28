"""Offline unit & integration tests for PostgresDbtWorkloadExecutor (Phase 17).

Covers all executor execution paths, timeouts, credential redaction, URI/selector
safety guards, fail-closed default binding, and Neon branch cleanup guarantees.
Zero external network, database, or GitHub calls.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from analytics.branch_remediation.approval_gate import (
    ApprovalError,
    ensure_pr_handoff_allowed,
)
from analytics.branch_remediation.models import (
    ApprovalRecord,
    PatchFileChange,
    ProposalStatus,
    RemediationProposal,
    VerificationRun,
    VerificationVerdict,
)
from analytics.branch_remediation.verifier import (
    run_allowlisted_dbt_command,
    run_branch_verification,
)
from analytics.branch_remediation.workload_executor import (
    PostgresDbtWorkloadExecutor,
    WorkloadExecutionError,
    build_minimal_dbt_env,
    extract_failed_rules_from_run_results,
    parse_and_validate_branch_uri,
    write_disposable_profiles_yml,
)
from analytics.execution.auth import (
    OIDCConfig,
    OIDCVerifier,
    rsa_public_key_to_jwk,
    sign_test_rs256_jwt,
)
from analytics.execution.neon_client import (
    NeonBranchClient,
    NeonBranchRecord,
    NeonHttpxTransport,
)
from analytics.fault_injection.isolation import (
    EXPECTED_NEON_PROJECT_ID,
    PROTECTED_DEV_BRANCH_ID,
)
from backend.app.api.remediation_routes import set_remediation_deps_override
from backend.app.core.auth import set_oidc_verifier_override
from backend.app.core.database import Base, get_db
from backend.app.main import create_app
from backend.app.models.incident import Incident
from backend.app.services.remediation_service import (
    RemediationServiceDeps,
    _default_workload_executor,
)
from backend.app.core.config import Settings

REPO_ROOT = Path(__file__).resolve().parents[2]
TARGET_SQL_PATH = "analytics/dbt/models/staging/stg_online_retail_ii.sql"
BASE_COMMIT = "abcdef1234567890"
ORIG_SQL = "SELECT price, quantity FROM {{ source('raw', 'online_retail_ii') }}"
SAFE_PROPOSED_SQL = "SELECT ROUND(price::numeric, 2) AS price, quantity FROM {{ source('raw', 'online_retail_ii') }}"
SECRET_PW = "s3cr3t_test_pw_never_leak"
CHILD_URI = f"postgresql://sandbox_user:{SECRET_PW}@ep-child-direct.ap-southeast-1.aws.neon.tech/driftmedic_dev?sslmode=require"
ISSUER = "https://idp.example.internal"
AUDIENCE = "driftmedic-remediation-api"


def _make_mock_neon_client(
    *,
    calls: list[tuple[str, str]],
    uri: str = CHILD_URI,
    fail_delete: bool = False,
) -> NeonBranchClient:
    def _handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path))
        if request.method == "POST" and request.url.path.endswith("/branches"):
            payload = json.loads(request.content.decode("utf-8"))
            b = payload["branch"]
            return httpx.Response(
                201,
                json={
                    "branch": {
                        "project_id": EXPECTED_NEON_PROJECT_ID,
                        "id": "br-sbx-exec-001",
                        "name": b["name"],
                        "parent_id": b["parent_id"],
                        "default": False,
                        "endpoint_host": "ep-child-direct.ap-southeast-1.aws.neon.tech",
                    }
                },
            )
        if request.method == "GET" and "connection_uri" in request.url.path:
            return httpx.Response(200, json={"uri": uri})
        if request.method == "DELETE":
            if fail_delete:
                return httpx.Response(500, json={"error": "simulated branch delete failure"})
            return httpx.Response(200, json={"deleted": True})
        return httpx.Response(404, json={"error": "not found"})

    http_client = httpx.Client(transport=httpx.MockTransport(_handler))
    return NeonBranchClient(
        project_id=EXPECTED_NEON_PROJECT_ID,
        approved_parent_branch_id=PROTECTED_DEV_BRANCH_ID,
        transport=NeonHttpxTransport(api_key="neon_test_api_key", client=http_client),
    )


def _make_domain_proposal(status: ProposalStatus = ProposalStatus.VALIDATED) -> RemediationProposal:
    return RemediationProposal(
        proposal_id="prop-exec-001",
        incident_id="inc-exec-001",
        candidate_patch_id="prop-exec-001",
        target_repository="hemanth-sai-2203/DriftMedic",
        base_commit=BASE_COMMIT,
        base_branch="main",
        target_files=[TARGET_SQL_PATH],
        patch_description="Normalize staging unit price precision",
        unified_diff="--- a\n+++ b\n",
        patch_hash="h" * 64,
        changed_file_hashes={TARGET_SQL_PATH: "c" * 64},
        rca_hypothesis_id="rca-1",
        evidence_ids=["DQ_G5_UNIT_PRICE_SOURCE_MATCH"],
        proposer_id=f"{ISSUER}|eng-alice",
        status=status,
    )


def _gen_auth_headers(priv, *, sub: str, roles: list[str]) -> dict[str, str]:
    now = int(datetime.now(timezone.utc).timestamp())
    tok = sign_test_rs256_jwt(
        private_key=priv,
        kid="k1",
        claims={
            "iss": ISSUER,
            "aud": AUDIENCE,
            "sub": sub,
            "roles": roles,
            "iat": now,
            "nbf": now - 10,
            "exp": now + 600,
        },
    )
    return {"Authorization": f"Bearer {tok}"}


@pytest.fixture(autouse=True)
def _cleanup():
    yield
    set_oidc_verifier_override(None)
    set_remediation_deps_override(None)


def test_successful_workload_execution_and_cleanup():
    calls: list[tuple[str, str]] = []
    neon = _make_mock_neon_client(calls=calls)
    commands_seen: list[tuple[str, str]] = []
    workspaces_seen: list[Path] = []
    profiles_contents: list[str] = []

    def _fake_dbt_runner(*, dbt_executable, subcommand, project_dir, profiles_dir, selectors, env, timeout_seconds):
        workspaces_seen.append(project_dir.parent)
        profiles_yml = profiles_dir / "profiles.yml"
        assert profiles_yml.is_file()
        profiles_contents.append(profiles_yml.read_text(encoding="utf-8"))
        phase = "after" if "ROUND(" in (project_dir / "models" / "staging" / "stg_online_retail_ii.sql").read_text(encoding="utf-8") else "before"
        commands_seen.append((phase, subcommand))
        results_file = project_dir / "target" / "run_results.json"
        results_file.parent.mkdir(parents=True, exist_ok=True)
        if phase == "before" and subcommand == "test":
            results_file.write_text(
                json.dumps({"results": [{"unique_id": "test.driftmedic.assert_dq_group5_price_invariants", "status": "fail"}]}),
                encoding="utf-8",
            )
        elif phase == "after" and subcommand == "test":
            results_file.write_text(
                json.dumps({"results": [{"unique_id": "test.driftmedic.assert_dq_group5_price_invariants", "status": "pass"}]}),
                encoding="utf-8",
            )
        return {
            "command": [subcommand, *selectors],
            "returncode": 0,
            "status": "SUCCESS",
            "stdout_tail": f"OK {phase} {subcommand}",
            "stderr_tail": "",
        }

    executor = PostgresDbtWorkloadExecutor(
        repo_root=REPO_ROOT,
        database_name="driftmedic_dev",
        selectors=("tag:staging",),
        dbt_runner=_fake_dbt_runner,
        db_probe=lambda tgt: {"database": tgt.database, "user": tgt.user, "status": "OK"},
    )
    prop = _make_domain_proposal()
    change = PatchFileChange(TARGET_SQL_PATH, ORIG_SQL, SAFE_PROPOSED_SQL)

    vrun = run_branch_verification(
        run_id="run_ok_001",
        proposal=prop,
        neon_client=neon,
        execute_branch_workload=lambda branch, client: executor.execute(
            branch=branch, neon_client=client, changes=[change]
        ),
    )

    assert vrun.verdict == VerificationVerdict.VERIFIED
    assert vrun.branch_cleaned_up is True
    assert vrun.dq_comparison is not None
    assert vrun.dq_comparison.resolved_target_failures == 1
    assert vrun.dq_comparison.new_regressions == 0
    assert ("before", "compile") in commands_seen
    assert ("before", "test") in commands_seen
    assert ("after", "compile") in commands_seen
    assert ("after", "run") in commands_seen
    assert ("after", "test") in commands_seen
    assert all(not ws.exists() for ws in workspaces_seen)
    assert all(SECRET_PW not in content for content in profiles_contents)
    assert any(m == "POST" and p.endswith("/branches") for m, p in calls)
    assert any(m == "DELETE" for m, _ in calls)


def test_dbt_compilation_failure_records_error_and_cleans_branch():
    calls: list[tuple[str, str]] = []
    neon = _make_mock_neon_client(calls=calls)

    def _compile_fail(*, subcommand, **kwargs):
        if subcommand == "compile":
            return {
                "command": ["compile"],
                "returncode": 2,
                "status": "ERROR",
                "stdout_tail": f"Connecting with {CHILD_URI}",
                "stderr_tail": f"Compilation Error using password {SECRET_PW}",
            }
        raise AssertionError("Should not run subsequent dbt commands after compile error")

    executor = PostgresDbtWorkloadExecutor(
        repo_root=REPO_ROOT,
        database_name="driftmedic_dev",
        dbt_runner=_compile_fail,
        db_probe=lambda tgt: {"database": tgt.database, "status": "OK"},
    )
    prop = _make_domain_proposal()
    change = PatchFileChange(TARGET_SQL_PATH, ORIG_SQL, SAFE_PROPOSED_SQL)

    vrun = run_branch_verification(
        run_id="run_cmp_fail",
        proposal=prop,
        neon_client=neon,
        execute_branch_workload=lambda branch, client: executor.execute(
            branch=branch, neon_client=client, changes=[change]
        ),
    )

    assert vrun.verdict == VerificationVerdict.FAILED
    assert vrun.before_state["dbt_status"] == "ERROR"
    assert vrun.before_state["failed_step"] == "compile"
    assert vrun.branch_cleaned_up is True
    assert any(m == "DELETE" for m, _ in calls)
    serialized = json.dumps(vrun.to_dict())
    assert SECRET_PW not in serialized


def test_postgres_probe_failure_redacts_secret_and_cleans_branch():
    calls: list[tuple[str, str]] = []
    neon = _make_mock_neon_client(calls=calls)

    def _bad_probe(_target):
        raise RuntimeError(f"connection failed for {CHILD_URI} password={SECRET_PW}")

    executor = PostgresDbtWorkloadExecutor(
        repo_root=REPO_ROOT,
        database_name="driftmedic_dev",
        db_probe=_bad_probe,
        dbt_runner=lambda **kwargs: pytest.fail("dbt must not run when PG probe fails"),
    )
    prop = _make_domain_proposal()
    change = PatchFileChange(TARGET_SQL_PATH, ORIG_SQL, SAFE_PROPOSED_SQL)

    vrun = run_branch_verification(
        run_id="run_pg_fail",
        proposal=prop,
        neon_client=neon,
        execute_branch_workload=lambda branch, client: executor.execute(
            branch=branch, neon_client=client, changes=[change]
        ),
    )

    assert vrun.verdict == VerificationVerdict.FAILED
    assert vrun.before_state["phase"] == "probe"
    assert vrun.branch_cleaned_up is True
    assert any(m == "DELETE" for m, _ in calls)
    assert SECRET_PW not in json.dumps(vrun.to_dict())


def test_dbt_command_timeout_returns_structured_error(tmp_path: Path):
    res = run_allowlisted_dbt_command(
        dbt_executable=sys.executable,
        subcommand="compile",
        project_dir=tmp_path,
        profiles_dir=tmp_path,
        selectors=[],
        env={},
        timeout_seconds=0.001,
    )
    assert res["status"] == "ERROR"
    assert res["returncode"] == -1
    assert isinstance(res["stderr_tail"], str)


def test_default_executor_fails_closed_when_live_disabled(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("PUBLIC_DEMO_MODE", "false")
    monkeypatch.setenv("BRANCH_VERIFICATION_LIVE_ENABLED", "false")
    settings = Settings()
    with pytest.raises(RuntimeError, match="BRANCH_VERIFICATION_LIVE_ENABLED is False"):
        _default_workload_executor(settings)


def test_cleanup_failure_blocks_approval_and_github_handoff():
    prop = _make_domain_proposal(status=ProposalStatus.APPROVED)
    vrun = VerificationRun(
        run_id="run_leak",
        proposal_id=prop.proposal_id,
        disposable_branch_id="br-sbx-leak",
        parent_branch_id=PROTECTED_DEV_BRANCH_ID,
        base_commit=BASE_COMMIT,
        patch_hash=prop.patch_hash,
        before_state={"failed_rules": ["R1"]},
        after_state={"failed_rules": [], "dbt_status": "SUCCESS"},
        dq_comparison=None,
        verdict=VerificationVerdict.VERIFIED,
        branch_cleaned_up=False,
    )
    approval = ApprovalRecord(
        proposal_id=prop.proposal_id,
        verification_run_id=vrun.run_id,
        approver_id=f"{ISSUER}|lead-bob",
        decision="APPROVED",
        approved_patch_hash=prop.patch_hash,
    )
    with pytest.raises(ApprovalError, match="not cleanly deleted"):
        ensure_pr_handoff_allowed(prop, approval, vrun, require_branch_cleanup=True)


def test_uri_selector_and_env_redaction_guards(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    # Reject pooled host
    with pytest.raises(WorkloadExecutionError, match="pooled"):
        parse_and_validate_branch_uri(
            "postgresql://u:p@ep-abc-pooler.ap-southeast-1.aws.neon.tech/driftmedic_dev"
        )
    # Reject production DB
    with pytest.raises(WorkloadExecutionError, match="forbidden database"):
        parse_and_validate_branch_uri(
            "postgresql://u:p@ep-abc.ap-southeast-1.aws.neon.tech/production"
        )
    # Reject unsafe selector
    with pytest.raises(WorkloadExecutionError, match="Unsafe dbt selector"):
        PostgresDbtWorkloadExecutor(
            repo_root=REPO_ROOT,
            database_name="driftmedic_dev",
            selectors=("tag:staging; rm -rf /",),
        )
    # Reject forbidden target
    with pytest.raises(WorkloadExecutionError, match="Forbidden dbt target"):
        write_disposable_profiles_yml(tmp_path, target_name="production")

    # Minimal env excludes unrelated secrets
    monkeypatch.setenv("NEON_API_KEY", "should_not_leak")
    monkeypatch.setenv("GITHUB_TOKEN", "should_not_leak")
    target = parse_and_validate_branch_uri(CHILD_URI, expected_database="driftmedic_dev")
    child_env = build_minimal_dbt_env(target)
    assert "NEON_API_KEY" not in child_env
    assert "GITHUB_TOKEN" not in child_env
    assert child_env["DBT_POSTGRES_PASSWORD"] == SECRET_PW
    assert child_env["DBT_POSTGRES_SSLMODE"] == "require"


def test_api_missing_executor_binding_fails_closed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "exec_api_test.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    with TestingSession() as db:
        db.add(
            Incident(
                id="inc-exec-api",
                title="Missing executor test",
                description="desc",
                source_pipeline="online_retail_ii",
                severity="HIGH",
                status="ROOT_CAUSE_IDENTIFIED",
            )
        )
        db.commit()

    priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    verifier = OIDCVerifier(
        OIDCConfig(issuer=ISSUER, audience=AUDIENCE),
        jwks={"keys": [rsa_public_key_to_jwk(priv.public_key(), kid="k1")]},
    )

    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("PUBLIC_DEMO_MODE", "false")
    monkeypatch.setenv("OIDC_AUTH_ENABLED", "true")
    monkeypatch.setenv("OIDC_ISSUER", ISSUER)
    monkeypatch.setenv("OIDC_AUDIENCE", AUDIENCE)
    monkeypatch.setenv("REMEDIATION_PRIVATE_API_ENABLED", "true")
    monkeypatch.setenv("REMEDIATION_TARGET_REPOSITORY", "hemanth-sai-2203/DriftMedic")
    monkeypatch.setenv("REMEDIATION_BASE_BRANCH", "main")
    monkeypatch.setenv("REMEDIATION_APPROVED_BASE_COMMIT", BASE_COMMIT)
    monkeypatch.setenv("BRANCH_VERIFICATION_LIVE_ENABLED", "false")

    calls: list[tuple[str, str]] = []
    deps = RemediationServiceDeps(
        file_loader=lambda c, p: ORIG_SQL,
        neon_client_factory=lambda _s: _make_mock_neon_client(calls=calls),
        # No workload_executor or branch_workload_executor injected!
    )

    app = create_app()

    def _override_get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db
    set_oidc_verifier_override(verifier)
    set_remediation_deps_override(deps)
    client = TestClient(app)
    hdr = _gen_auth_headers(priv, sub="eng-1", roles=["engineer"])

    created = client.post(
        "/api/v1/remediation/proposals",
        headers=hdr,
        json={
            "incident_id": "inc-exec-api",
            "target_file_path": TARGET_SQL_PATH,
            "base_commit": BASE_COMMIT,
            "proposed_content": SAFE_PROPOSED_SQL,
            "patch_description": "Verify fail-closed binding",
        },
    ).json()
    client.post(f"/api/v1/remediation/proposals/{created['id']}/validate", headers=hdr)

    rver = client.post(
        f"/api/v1/remediation/proposals/{created['id']}/verify",
        headers=hdr,
        json={},
    )
    assert rver.status_code == 403
    assert "BRANCH_VERIFICATION_LIVE_ENABLED is False" in rver.json()["detail"]
    assert not calls  # Branch must never be provisioned when executor fails closed


def test_default_selectors_target_real_staging_models(monkeypatch: pytest.MonkeyPatch):
    from analytics.branch_remediation.workload_executor import DEFAULT_DBT_VERIFY_SELECTORS

    monkeypatch.delenv("DBT_VERIFY_SELECTORS", raising=False)
    settings = Settings()
    assert settings.dbt_verify_selectors == DEFAULT_DBT_VERIFY_SELECTORS
    assert "tag:staging" not in settings.dbt_verify_selectors
    for model_name in settings.dbt_verify_selectors:
        assert (REPO_ROOT / "analytics" / "dbt" / "models" / "staging" / f"{model_name}.sql").is_file()


def test_zero_matched_dbt_nodes_fails_verification():
    calls: list[tuple[str, str]] = []
    neon = _make_mock_neon_client(calls=calls)

    def _empty_match_runner(*, subcommand, project_dir, selectors, **kwargs):
        results_file = project_dir / "target" / "run_results.json"
        results_file.parent.mkdir(parents=True, exist_ok=True)
        results_file.write_text(json.dumps({"results": []}), encoding="utf-8")
        return {
            "command": [subcommand, *selectors],
            "returncode": 0,
            "status": "SUCCESS",
            "stdout_tail": "The selection criterion 'tag:staging' does not match any enabled nodes",
            "stderr_tail": "",
        }

    executor = PostgresDbtWorkloadExecutor(
        repo_root=REPO_ROOT,
        database_name="driftmedic_dev",
        selectors=("tag:staging",),
        dbt_runner=_empty_match_runner,
        db_probe=lambda tgt: {"database": tgt.database, "status": "OK"},
    )
    prop = _make_domain_proposal()
    change = PatchFileChange(TARGET_SQL_PATH, ORIG_SQL, SAFE_PROPOSED_SQL)

    vrun = run_branch_verification(
        run_id="run_empty_sel",
        proposal=prop,
        neon_client=neon,
        execute_branch_workload=lambda branch, client: executor.execute(
            branch=branch, neon_client=client, changes=[change]
        ),
    )
    assert vrun.verdict == VerificationVerdict.FAILED
    assert vrun.before_state["dbt_status"] == "ERROR"
    assert "DBT_SELECTOR_MATCHED_NO_NODES" in vrun.before_state["failed_rules"]
    assert vrun.branch_cleaned_up is True
    assert any(m == "DELETE" for m, _ in calls)


def test_unrelated_node_only_still_fails_expected_staging_selector():
    calls: list[tuple[str, str]] = []
    neon = _make_mock_neon_client(calls=calls)

    def _unrelated_only_runner(*, subcommand, project_dir, selectors, **kwargs):
        results_file = project_dir / "target" / "run_results.json"
        results_file.parent.mkdir(parents=True, exist_ok=True)
        # Only an unrelated model ran — intended staging models are missing!
        results_file.write_text(
            json.dumps({"results": [{"unique_id": "model.driftmedic.unrelated_model", "status": "success"}]}),
            encoding="utf-8",
        )
        return {
            "command": [subcommand, *selectors],
            "returncode": 0,
            "status": "SUCCESS",
            "stdout_tail": "Done. PASS=1 WARN=0 ERROR=0 SKIP=0 TOTAL=1",
            "stderr_tail": "",
        }

    executor = PostgresDbtWorkloadExecutor(
        repo_root=REPO_ROOT,
        database_name="driftmedic_dev",
        dbt_runner=_unrelated_only_runner,
        db_probe=lambda tgt: {"database": tgt.database, "status": "OK"},
    )
    prop = _make_domain_proposal()
    change = PatchFileChange(TARGET_SQL_PATH, ORIG_SQL, SAFE_PROPOSED_SQL)

    vrun = run_branch_verification(
        run_id="run_unrelated_only",
        proposal=prop,
        neon_client=neon,
        execute_branch_workload=lambda branch, client: executor.execute(
            branch=branch, neon_client=client, changes=[change]
        ),
    )
    assert vrun.verdict == VerificationVerdict.FAILED
    assert vrun.before_state["dbt_status"] == "ERROR"
    assert "DBT_SELECTOR_MATCHED_NO_NODES" in vrun.before_state["failed_rules"]
    assert "stg_online_retail_ii" in vrun.before_state["error"]
    assert vrun.branch_cleaned_up is True
    assert any(m == "DELETE" for m, _ in calls)

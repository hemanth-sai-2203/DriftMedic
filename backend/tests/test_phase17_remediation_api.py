"""Comprehensive offline integration tests for Official Phase 17 (Mode B private workflow).

Uses real generated RSA-2048 keys, mocked JWKS rotation, httpx.MockTransport for
NeonHttpxTransport and GitHubHttpxTransport, and disposable SQLite databases.
Zero network calls, zero live Neon/GitHub/OIDC traffic, zero modification of user DB.
"""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from analytics.branch_remediation.models import PatchFileChange
from analytics.branch_remediation.verifier import (
    prepare_isolated_dbt_workspace,
    run_allowlisted_dbt_command,
)
from analytics.execution.auth import (
    AuthError,
    OIDCConfig,
    OIDCVerifier,
    rsa_public_key_to_jwk,
    sign_test_rs256_jwt,
)
from analytics.execution.neon_client import (
    NeonBranchClient,
    NeonBranchError,
    NeonHttpxTransport,
)
from analytics.branch_remediation.github_handoff import GitHubHttpxTransport
from analytics.fault_injection.isolation import (
    EXPECTED_NEON_PROJECT_ID,
    PROTECTED_DEV_BRANCH_ID,
    PROTECTED_PRODUCTION_BRANCH_ID,
)
from backend.app.api.remediation_routes import set_remediation_deps_override
from backend.app.core.auth import set_oidc_verifier_override
from backend.app.core.config import ConfigurationError, Settings
from backend.app.core.database import Base, get_db
from backend.app.main import create_app
from backend.app.models import incident as _inc_models  # noqa: F401
from backend.app.models import remediation as _rem_models  # noqa: F401
from backend.app.models.incident import Incident
from backend.app.models.remediation import RemediationAuditEvent
from backend.app.services.remediation_service import (
    RemediationServiceDeps,
    verify_proposal_audit_chain,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
TARGET_SQL_PATH = "analytics/dbt/models/staging/stg_online_retail_ii.sql"
BASE_COMMIT = "abcdef1234567890"
ORIG_SQL = "SELECT price, quantity FROM {{ source('raw', 'online_retail_ii') }}"
SAFE_PROPOSED_SQL = "SELECT ROUND(price::numeric, 2) AS price, quantity FROM {{ source('raw', 'online_retail_ii') }}"
ISSUER = "https://idp.example.internal"
AUDIENCE = "driftmedic-remediation-api"


def _gen_rsa_pair():
    priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return priv, priv.public_key()


def _make_jwt(priv, kid: str, *, sub: str, roles: list[str], iss: str = ISSUER, aud: str = AUDIENCE, exp_offset_s: int = 600) -> str:
    now = int(datetime.now(timezone.utc).timestamp())
    return sign_test_rs256_jwt(
        private_key=priv,
        kid=kid,
        claims={
            "iss": iss,
            "aud": aud,
            "sub": sub,
            "roles": roles,
            "iat": now,
            "nbf": now - 10,
            "exp": now + exp_offset_s,
            "jti": f"tok-{sub}-{kid}",
        },
    )


def _setup_private_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, deps: RemediationServiceDeps | None = None, jwks_docs: list[dict[str, Any]] | None = None):
    db_file = tmp_path / "phase17_test.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)

    with TestingSession() as db:
        inc = Incident(
            id="inc-p17-001",
            title="Unit price scale drift",
            description="Synthetic test incident",
            source_pipeline="online_retail_ii",
            severity="HIGH",
            status="ROOT_CAUSE_IDENTIFIED",
        )
        db.add(inc)
        db.commit()

    priv1, pub1 = _gen_rsa_pair()
    jwks = {"keys": [rsa_public_key_to_jwk(pub1, kid="key-1")]}
    verifier = OIDCVerifier(OIDCConfig(issuer=ISSUER, audience=AUDIENCE), jwks=jwks)

    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("PUBLIC_DEMO_MODE", "false")
    monkeypatch.setenv("PUBLIC_INTERACTIVE_LAB_ENABLED", "false")
    monkeypatch.setenv("OIDC_AUTH_ENABLED", "true")
    monkeypatch.setenv("OIDC_ISSUER", ISSUER)
    monkeypatch.setenv("OIDC_AUDIENCE", AUDIENCE)
    monkeypatch.setenv("OIDC_JWKS_URL", "https://idp.example.internal/.well-known/jwks.json")
    monkeypatch.setenv("REMEDIATION_PRIVATE_API_ENABLED", "true")
    monkeypatch.setenv("REMEDIATION_TARGET_REPOSITORY", "hemanth-sai-2203/DriftMedic")
    monkeypatch.setenv("REMEDIATION_BASE_BRANCH", "main")
    monkeypatch.setenv("REMEDIATION_APPROVED_BASE_COMMIT", BASE_COMMIT)
    monkeypatch.setenv("BRANCH_VERIFICATION_LIVE_ENABLED", "false")
    monkeypatch.setenv("GITHUB_PR_LIVE_ENABLED", "false")
    monkeypatch.setenv("NEON_PROJECT_ID", EXPECTED_NEON_PROJECT_ID)
    monkeypatch.setenv("NEON_APPROVED_PARENT_BRANCH_ID", PROTECTED_DEV_BRANCH_ID)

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
    return client, TestingSession, priv1, engine


@pytest.fixture(autouse=True)
def _cleanup_overrides():
    yield
    set_oidc_verifier_override(None)
    set_remediation_deps_override(None)


def test_oidc_jwks_caching_and_key_rotation():
    priv1, pub1 = _gen_rsa_pair()
    priv2, pub2 = _gen_rsa_pair()
    fetch_count = {"n": 0}

    def _fetcher():
        fetch_count["n"] += 1
        if fetch_count["n"] == 1:
            return {"keys": [rsa_public_key_to_jwk(pub1, kid="kid-1")]}
        return {
            "keys": [
                rsa_public_key_to_jwk(pub1, kid="kid-1"),
                rsa_public_key_to_jwk(pub2, kid="kid-2"),
            ]
        }

    verifier = OIDCVerifier(
        OIDCConfig(issuer=ISSUER, audience=AUDIENCE),
        jwks=None,
        jwks_fetcher=_fetcher,
        jwks_cache_ttl_seconds=300.0,
        min_refresh_interval_seconds=0.0,
    )
    t1 = _make_jwt(priv1, "kid-1", sub="eng-1", roles=["engineer"])
    p1 = verifier.verify_token(t1)
    assert p1.subject == "eng-1"
    assert fetch_count["n"] == 1

    # Second call uses cache (no refetch)
    verifier.verify_token(t1)
    assert fetch_count["n"] == 1

    # Rotated key triggers safe refresh
    t2 = _make_jwt(priv2, "kid-2", sub="app-1", roles=["approver"])
    p2 = verifier.verify_token(t2)
    assert p2.subject == "app-1"
    assert fetch_count["n"] == 2

    # Unknown kid fails closed
    priv3, _ = _gen_rsa_pair()
    with pytest.raises(AuthError):
        verifier.verify_token(_make_jwt(priv3, "kid-unknown", sub="x", roles=["admin"]))


def test_config_flags_fail_closed(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("PUBLIC_DEMO_MODE", "true")
    monkeypatch.setenv("REMEDIATION_PRIVATE_API_ENABLED", "true")
    monkeypatch.setenv("OIDC_AUTH_ENABLED", "true")
    with pytest.raises(ConfigurationError):
        Settings()

    monkeypatch.setenv("PUBLIC_DEMO_MODE", "false")
    monkeypatch.setenv("OIDC_AUTH_ENABLED", "false")
    with pytest.raises(ConfigurationError):
        Settings()

    monkeypatch.setenv("OIDC_AUTH_ENABLED", "true")
    monkeypatch.setenv("REMEDIATION_PRIVATE_API_ENABLED", "false")
    monkeypatch.setenv("BRANCH_VERIFICATION_LIVE_ENABLED", "true")
    monkeypatch.delenv("NEON_API_KEY", raising=False)
    with pytest.raises(ConfigurationError):
        Settings()


def test_private_routes_fail_closed_without_auth_and_in_public_demo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    client, _, priv, _ = _setup_private_app(tmp_path, monkeypatch)

    # No bearer token -> 401
    assert client.get("/api/v1/remediation/proposals").status_code == 401

    # Invalid signature -> 401
    other_priv, _ = _gen_rsa_pair()
    bad_sig = _make_jwt(other_priv, "key-1", sub="evil", roles=["admin"])
    assert client.get(
        "/api/v1/remediation/proposals", headers={"Authorization": f"Bearer {bad_sig}"}
    ).status_code == 401

    # Wrong issuer / audience / expired -> 401
    for bad_tok in (
        _make_jwt(priv, "key-1", sub="a", roles=["viewer"], iss="https://wrong.example"),
        _make_jwt(priv, "key-1", sub="a", roles=["viewer"], aud="wrong-aud"),
        _make_jwt(priv, "key-1", sub="a", roles=["viewer"], exp_offset_s=-120),
    ):
        assert client.get(
            "/api/v1/remediation/proposals", headers={"Authorization": f"Bearer {bad_tok}"}
        ).status_code == 401

    # Viewer lacks propose permission -> 403
    viewer_tok = _make_jwt(priv, "key-1", sub="viewer-1", roles=["viewer"])
    assert client.get(
        "/api/v1/remediation/proposals", headers={"Authorization": f"Bearer {viewer_tok}"}
    ).status_code == 200
    assert client.post(
        "/api/v1/remediation/proposals",
        headers={"Authorization": f"Bearer {viewer_tok}"},
        json={
            "incident_id": "inc-p17-001",
            "target_file_path": TARGET_SQL_PATH,
            "base_commit": BASE_COMMIT,
            "proposed_content": SAFE_PROPOSED_SQL,
            "patch_description": "Attempt unauthorized propose",
        },
    ).status_code == 403

    # Caller-supplied proposer_id / original_content rejected by schema (422)
    eng_tok = _make_jwt(priv, "key-1", sub="eng-1", roles=["engineer"])
    assert client.post(
        "/api/v1/remediation/proposals",
        headers={"Authorization": f"Bearer {eng_tok}"},
        json={
            "incident_id": "inc-p17-001",
            "target_file_path": TARGET_SQL_PATH,
            "base_commit": BASE_COMMIT,
            "proposed_content": SAFE_PROPOSED_SQL,
            "patch_description": "Spoof attempt",
            "proposer_id": "spoofed",
        },
    ).status_code == 422

    # Private API disabled -> 403
    monkeypatch.setenv("REMEDIATION_PRIVATE_API_ENABLED", "false")
    assert client.get(
        "/api/v1/remediation/proposals", headers={"Authorization": f"Bearer {viewer_tok}"}
    ).status_code == 403


def test_full_persisted_phase17_lifecycle_with_mock_neon_and_github_httpx(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    neon_calls: list[tuple[str, str]] = []
    gh_calls: list[tuple[str, str, dict[str, Any] | None]] = []

    def _neon_handler(request: httpx.Request) -> httpx.Response:
        neon_calls.append((request.method, request.url.path))
        if request.method == "POST" and request.url.path.endswith("/branches"):
            payload = json.loads(request.content.decode("utf-8"))
            b = payload["branch"]
            return httpx.Response(
                201,
                json={
                    "branch": {
                        "project_id": EXPECTED_NEON_PROJECT_ID,
                        "id": "br-sbx-child-p17",
                        "name": b["name"],
                        "parent_id": b["parent_id"],
                        "default": False,
                        "endpoint_host": "ep-child-direct.ap-southeast-1.aws.neon.tech",
                    }
                },
            )
        if request.method == "GET" and "connection_uri" in request.url.path:
            return httpx.Response(
                200,
                json={"uri": "postgresql://ro_user:fake_pw@ep-child-direct.ap-southeast-1.aws.neon.tech/driftmedic_dev?sslmode=require"},
            )
        if request.method == "DELETE":
            return httpx.Response(200, json={"deleted": True})
        return httpx.Response(404, json={"error": "not found"})

    def _gh_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8")) if request.content else None
        gh_calls.append((request.method, request.url.path, body))
        if request.method == "GET" and "/git/ref/heads/" in request.url.path:
            return httpx.Response(200, json={"object": {"sha": BASE_COMMIT}})
        if request.method == "POST" and request.url.path.endswith("/git/refs"):
            return httpx.Response(201, json={"ref": body["ref"]})
        if request.method == "GET" and "/contents/" in request.url.path:
            return httpx.Response(200, json={"sha": "blob-sha-001"})
        if request.method == "PUT" and "/contents/" in request.url.path:
            return httpx.Response(200, json={"commit": {"sha": "new-commit-001"}})
        if request.method == "POST" and request.url.path.endswith("/pulls"):
            return httpx.Response(
                201,
                json={
                    "number": 107,
                    "html_url": "https://github.com/hemanth-sai-2203/DriftMedic/pull/107",
                },
            )
        return httpx.Response(404, json={"message": "unexpected path"})

    neon_http = httpx.Client(transport=httpx.MockTransport(_neon_handler))
    gh_http = httpx.Client(transport=httpx.MockTransport(_gh_handler))

    def _neon_factory(_settings):
        transport = NeonHttpxTransport(api_key="neon_test_key_never_logged", client=neon_http)
        return NeonBranchClient(
            project_id=EXPECTED_NEON_PROJECT_ID,
            approved_parent_branch_id=PROTECTED_DEV_BRANCH_ID,
            transport=transport,
        )

    def _gh_factory(_settings):
        return GitHubHttpxTransport(token="ghp_test_token_never_logged", client=gh_http)

    deps = RemediationServiceDeps(
        file_loader=lambda commit, path: ORIG_SQL,
        neon_client_factory=_neon_factory,
        workload_executor=lambda branch_id, prop: (
            {"failed_rules": ["DQ_G5_UNIT_PRICE_SOURCE_MATCH"], "dbt_status": "SUCCESS"},
            {"failed_rules": [], "dbt_status": "SUCCESS"},
        ),
        github_transport_factory=_gh_factory,
    )

    client, SessionLocal, priv, _ = _setup_private_app(tmp_path, monkeypatch, deps=deps)
    eng_hdr = {"Authorization": f"Bearer {_make_jwt(priv, 'key-1', sub='eng-alice', roles=['engineer'])}"}
    app_hdr = {"Authorization": f"Bearer {_make_jwt(priv, 'key-1', sub='lead-bob', roles=['approver'])}"}
    eng_and_app_hdr = {
        "Authorization": f"Bearer {_make_jwt(priv, 'key-1', sub='eng-alice', roles=['engineer', 'approver'])}"
    }

    # 1. Create proposal (idempotent)
    create_body = {
        "incident_id": "inc-p17-001",
        "target_file_path": TARGET_SQL_PATH,
        "base_commit": BASE_COMMIT,
        "proposed_content": SAFE_PROPOSED_SQL,
        "patch_description": "Normalize staging unit price precision",
        "rca_hypothesis_id": "rca_cand_1_price",
        "evidence_ids": ["DQ_G5_UNIT_PRICE_SOURCE_MATCH"],
        "idempotency_key": "idem-prop-1",
    }
    r1 = client.post("/api/v1/remediation/proposals", headers=eng_hdr, json=create_body)
    assert r1.status_code == 201
    prop = r1.json()
    prop_id = prop["id"]
    assert prop["status"] == "PROPOSED"
    assert prop["proposer_identity"] == f"{ISSUER}|eng-alice"

    r1_dup = client.post("/api/v1/remediation/proposals", headers=eng_hdr, json=create_body)
    assert r1_dup.status_code == 201
    assert r1_dup.json()["id"] == prop_id

    # 2. Validate proposal
    rv = client.post(f"/api/v1/remediation/proposals/{prop_id}/validate", headers=eng_hdr)
    assert rv.status_code == 200
    assert rv.json()["status"] == "VALIDATED"
    patch_hash = rv.json()["patch_hash"]
    assert rv.json()["unified_diff"]

    # 3. Verify on disposable Neon child branch (mock HTTP)
    rver = client.post(
        f"/api/v1/remediation/proposals/{prop_id}/verify",
        headers=eng_hdr,
        json={"idempotency_key": "idem-ver-1"},
    )
    assert rver.status_code == 200
    ver = rver.json()
    assert ver["verdict"] == "VERIFIED"
    assert ver["branch_cleaned_up"] is True
    assert ver["cleanup_status"] == "DELETED"
    assert any(m == "POST" and p.endswith("/branches") for m, p in neon_calls)
    assert any(m == "DELETE" for m, _ in neon_calls)

    # Idempotent verify returns same run without creating another branch
    rver_dup = client.post(
        f"/api/v1/remediation/proposals/{prop_id}/verify",
        headers=eng_hdr,
        json={"idempotency_key": "idem-ver-1"},
    )
    assert rver_dup.status_code == 200
    assert rver_dup.json()["id"] == ver["id"]
    assert sum(1 for m, p in neon_calls if m == "POST" and p.endswith("/branches")) == 1

    # 4. Self-approval blocked (SoD) even with both roles
    assert client.post(
        f"/api/v1/remediation/proposals/{prop_id}/approve",
        headers=eng_and_app_hdr,
        json={"verification_run_id": ver["id"], "expected_patch_hash": patch_hash},
    ).status_code == 403

    # Stale hash blocked (409)
    assert client.post(
        f"/api/v1/remediation/proposals/{prop_id}/approve",
        headers=app_hdr,
        json={"verification_run_id": ver["id"], "expected_patch_hash": "0" * 64},
    ).status_code == 409

    # PR handoff before approval blocked (409)
    assert client.post(
        f"/api/v1/remediation/proposals/{prop_id}/handoff",
        headers=app_hdr,
        json={"source_branch": "driftmedic/fix-test"},
    ).status_code == 409

    # 5. Independent approval succeeds
    ra = client.post(
        f"/api/v1/remediation/proposals/{prop_id}/approve",
        headers=app_hdr,
        json={
            "verification_run_id": ver["id"],
            "expected_patch_hash": patch_hash,
            "reason": "DQ resolved with zero regressions and clean branch teardown.",
        },
    )
    assert ra.status_code == 200
    assert ra.json()["approver_identity"] == f"{ISSUER}|lead-bob"

    # Duplicate approval rejected (409)
    assert client.post(
        f"/api/v1/remediation/proposals/{prop_id}/approve",
        headers=app_hdr,
        json={"verification_run_id": ver["id"], "expected_patch_hash": patch_hash},
    ).status_code == 409

    # 6. Draft PR handoff via real GitHubHttpxTransport (mocked)
    # Protected source branch rejected
    assert client.post(
        f"/api/v1/remediation/proposals/{prop_id}/handoff",
        headers=app_hdr,
        json={"source_branch": "main"},
    ).status_code == 403

    rh = client.post(
        f"/api/v1/remediation/proposals/{prop_id}/handoff",
        headers=app_hdr,
        json={"source_branch": "driftmedic/fix-price-001", "idempotency_key": "idem-pr-1"},
    )
    assert rh.status_code == 200
    handoff = rh.json()
    assert handoff["status"] == "CREATED"
    assert handoff["draft"] is True
    assert handoff["pr_number"] == 107
    assert any(m == "POST" and p.endswith("/git/refs") for m, p, _ in gh_calls)
    assert any(m == "PUT" and TARGET_SQL_PATH in p for m, p, _ in gh_calls)
    assert any(m == "POST" and p.endswith("/pulls") and (b or {}).get("draft") is True for m, p, b in gh_calls)

    # Duplicate handoff returns same record (no second PR created)
    rh_dup = client.post(
        f"/api/v1/remediation/proposals/{prop_id}/handoff",
        headers=app_hdr,
        json={"source_branch": "driftmedic/fix-price-001", "idempotency_key": "idem-pr-1"},
    )
    assert rh_dup.status_code == 200
    assert rh_dup.json()["id"] == handoff["id"]
    assert sum(1 for m, p, _ in gh_calls if m == "POST" and p.endswith("/pulls")) == 1

    # Post-handoff rejection forbidden (409)
    assert client.post(
        f"/api/v1/remediation/proposals/{prop_id}/reject",
        headers=app_hdr,
        json={"reason": "Too late"},
    ).status_code == 409

    # 7. Audit hash chain integrity check
    with SessionLocal() as db:
        events = (
            db.query(RemediationAuditEvent)
            .filter(RemediationAuditEvent.proposal_id == prop_id)
            .order_by(RemediationAuditEvent.seq.asc())
            .all()
        )
        assert len(events) >= 6
        assert verify_proposal_audit_chain(events) is True
        events[2].action = "TAMPERED_ACTION"
        assert verify_proposal_audit_chain(events) is False


def test_candidate_change_invalidates_prior_verification_and_cleanup_failure_blocks_approval(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    def _neon_cleanup_fail_handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            payload = json.loads(request.content.decode("utf-8"))
            b = payload["branch"]
            return httpx.Response(
                201,
                json={
                    "branch": {
                        "project_id": EXPECTED_NEON_PROJECT_ID,
                        "id": "br-sbx-leak",
                        "name": b["name"],
                        "parent_id": b["parent_id"],
                        "default": False,
                    }
                },
            )
        return httpx.Response(500, json={"error": "simulated cleanup failure"})

    neon_http = httpx.Client(transport=httpx.MockTransport(_neon_cleanup_fail_handler))
    deps = RemediationServiceDeps(
        file_loader=lambda commit, path: ORIG_SQL,
        neon_client_factory=lambda _s: NeonBranchClient(
            project_id=EXPECTED_NEON_PROJECT_ID,
            approved_parent_branch_id=PROTECTED_DEV_BRANCH_ID,
            transport=NeonHttpxTransport(api_key="neon_key_test", client=neon_http),
        ),
        workload_executor=lambda _bid, _p: (
            {"failed_rules": ["R1"]},
            {"failed_rules": [], "dbt_status": "SUCCESS"},
        ),
    )

    client, _, priv, _ = _setup_private_app(tmp_path, monkeypatch, deps=deps)
    eng_hdr = {"Authorization": f"Bearer {_make_jwt(priv, 'key-1', sub='eng-1', roles=['engineer'])}"}
    app_hdr = {"Authorization": f"Bearer {_make_jwt(priv, 'key-1', sub='app-1', roles=['approver'])}"}

    r = client.post(
        "/api/v1/remediation/proposals",
        headers=eng_hdr,
        json={
            "incident_id": "inc-p17-001",
            "target_file_path": TARGET_SQL_PATH,
            "base_commit": BASE_COMMIT,
            "proposed_content": SAFE_PROPOSED_SQL,
            "patch_description": "Test cleanup failure",
        },
    )
    prop_id = r.json()["id"]
    orig_hash = r.json()["patch_hash"]
    client.post(f"/api/v1/remediation/proposals/{prop_id}/validate", headers=eng_hdr)

    ver = client.post(
        f"/api/v1/remediation/proposals/{prop_id}/verify",
        headers=eng_hdr,
        json={},
    ).json()
    assert ver["cleanup_status"] == "CLEANUP_FAILED"
    assert ver["branch_cleaned_up"] is False
    assert client.get(f"/api/v1/remediation/proposals/{prop_id}", headers=eng_hdr).json()["status"] == "CLEANUP_FAILED"

    # Approval blocked when branch cleanup failed
    assert client.post(
        f"/api/v1/remediation/proposals/{prop_id}/approve",
        headers=app_hdr,
        json={"verification_run_id": ver["id"], "expected_patch_hash": orig_hash},
    ).status_code == 409

    # Updating candidate generates a new patch hash and resets status to PROPOSED
    upd = client.patch(
        f"/api/v1/remediation/proposals/{prop_id}",
        headers=eng_hdr,
        json={"proposed_content": SAFE_PROPOSED_SQL + "\n-- adjusted\n"},
    )
    assert upd.status_code == 200
    assert upd.json()["status"] == "PROPOSED"
    assert upd.json()["patch_hash"] != orig_hash


def test_isolated_dbt_workspace_and_allowlisted_command_safety():
    ws = prepare_isolated_dbt_workspace(
        repo_root=REPO_ROOT,
        changes=[
            PatchFileChange(
                relative_path=TARGET_SQL_PATH,
                original_content=ORIG_SQL,
                proposed_content="SELECT 1 AS safe_col",
            )
        ],
    )
    try:
        patched = (ws / TARGET_SQL_PATH).read_text(encoding="utf-8")
        assert patched == "SELECT 1 AS safe_col"
        # Disallowed dbt command rejected
        with pytest.raises(ValueError):
            run_allowlisted_dbt_command(
                dbt_executable="dbt",
                subcommand="run-operation",
                project_dir=ws / "analytics" / "dbt",
                profiles_dir=ws,
                selectors=[],
                env={},
            )
    finally:
        import shutil

        shutil.rmtree(ws, ignore_errors=True)

    # Path traversal rejected
    with pytest.raises(RuntimeError):
        prepare_isolated_dbt_workspace(
            repo_root=REPO_ROOT,
            changes=[
                PatchFileChange(
                    relative_path="analytics/dbt/models/../../escape.sql",
                    original_content="SELECT 1",
                    proposed_content="SELECT 2",
                )
            ],
        )


def test_metrics_protection_and_mcp_loopback_guard(monkeypatch: pytest.MonkeyPatch):
    # Metrics unprotected in production -> 404 (disabled by default)
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("DATABASE_URL", "sqlite:///./ignored_for_metrics_test.db")
    monkeypatch.delenv("METRICS_AUTH_TOKEN", raising=False)
    monkeypatch.delenv("METRICS_ENABLED", raising=False)
    prod_app = create_app()
    prod_client = TestClient(prod_app)
    assert prod_client.get("/metrics").status_code == 404

    # Metrics with Bearer token -> 401 without, 200 with
    monkeypatch.setenv("METRICS_AUTH_TOKEN", "secret-metrics-tok-123")
    monkeypatch.setenv("METRICS_ENABLED", "true")
    tok_app = create_app()
    tok_client = TestClient(tok_app)
    assert tok_client.get("/metrics").status_code == 401
    assert tok_client.get(
        "/metrics", headers={"Authorization": "Bearer secret-metrics-tok-123"}
    ).status_code == 200

    # MCP CLI rejects non-loopback host without opt-in
    monkeypatch.delenv("MCP_ALLOW_NON_LOOPBACK", raising=False)
    proc = subprocess.run(
        [sys.executable, "-m", "analytics.investigation.cli", "serve-mcp", "--host", "0.0.0.0", "--port", "8099"],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert proc.returncode != 0
    assert "Refusing to bind MCP" in (proc.stderr + proc.stdout)


def test_alembic_0003_full_disposable_sqlite_cycle(tmp_path: Path):
    db_file = tmp_path / "alembic_p17.db"
    env = {"DATABASE_URL": f"sqlite:///{db_file}"}
    import os

    full_env = {**os.environ, **env}
    for args in (
        ["alembic", "-c", "backend/alembic.ini", "upgrade", "head"],
        ["alembic", "-c", "backend/alembic.ini", "upgrade", "head"],
        ["alembic", "-c", "backend/alembic.ini", "downgrade", "0002_incident_investigations"],
        ["alembic", "-c", "backend/alembic.ini", "upgrade", "head"],
        ["alembic", "-c", "backend/alembic.ini", "downgrade", "base"],
        ["alembic", "-c", "backend/alembic.ini", "upgrade", "head"],
    ):
        proc = subprocess.run(
            args, cwd=str(REPO_ROOT), env=full_env, capture_output=True, text=True, timeout=60
        )
        assert proc.returncode == 0, f"{args} failed:\n{proc.stdout}\n{proc.stderr}"

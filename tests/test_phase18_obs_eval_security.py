"""Offline tests for Official Phase 18: Observability, Evaluation, and Security."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone

import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from analytics.evaluation.harness import (
    evaluate_agent_outcomes,
    evaluate_lineage_edges,
    evaluate_rca_cases,
)
from analytics.execution.audit_log import AuditIntegrityError, SignedAuditLog
from analytics.execution.auth import (
    AuthError,
    OIDCConfig,
    OIDCVerifier,
    rsa_public_key_to_jwk,
    sign_test_rs256_jwt,
)
from analytics.observability.langfuse_bridge import LangfuseBridge, LangfuseConfig
from analytics.observability.logging import (
    JSONLogFormatter,
    redact_sensitive,
    set_correlation_id,
    validate_correlation_id,
)
from analytics.observability.metrics import DriftMedicMetrics
from analytics.security.rbac import Permission, authorize_mcp_tool, authorize_principal
from backend.app.main import create_app


def _make_verifier_and_key():
    priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = rsa_public_key_to_jwk(priv.public_key(), kid="test-k1")
    cfg = OIDCConfig(issuer="https://idp.example.test", audience="driftmedic-api")
    return OIDCVerifier(cfg, {"keys": [jwk]}), priv


def test_structured_logging_redacts_secrets_and_propagates_correlation_id():
    corr = validate_correlation_id("bad id with spaces!!")
    assert corr.startswith("dm-")
    set_correlation_id("req-12345")

    fmt = JSONLogFormatter(service="driftmedic-test", environment="test")
    record = logging.LogRecord(
        name="driftmedic.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="Connected to postgresql://user:supersecret@host/db with Bearer eyJhbGciOi.abc.def",
        args=(),
        exc_info=None,
    )
    record.fields = {"api_key": "sk-live-secret", "incident_id": "inc-1"}
    parsed = json.loads(fmt.format(record))
    assert parsed["correlation_id"] == "req-12345"
    assert "supersecret" not in parsed["message"]
    assert "eyJhbGciOi" not in parsed["message"]
    assert parsed["fields"]["api_key"] == "[REDACTED]"
    assert parsed["fields"]["incident_id"] == "inc-1"
    assert redact_sensitive({"database_url": "postgres://a:b@h/d"})["database_url"] == "[REDACTED]"


def test_prometheus_metrics_endpoint_and_registry():
    m = DriftMedicMetrics()
    m.api_requests_total.labels(method="GET", route="/health/live", status_code="200").inc()
    m.safety_blocks_total.labels(reason="sod_violation").inc()
    body = m.render_prometheus().decode("utf-8")
    assert "driftmedic_api_requests_total" in body
    assert "driftmedic_safety_blocks_total" in body

    client = TestClient(create_app())
    resp = client.get("/metrics")
    assert resp.status_code == 200
    assert "driftmedic_api_requests_total" in resp.text


def test_langfuse_bridge_disabled_and_failure_isolated():
    # Disabled mode does nothing
    off_bridge = LangfuseBridge(LangfuseConfig(enabled=False))
    assert off_bridge.start_trace(name="inv", correlation_id="c1", metadata={}) is None

    class _FailingClient:
        def trace(self, **kwargs):
            raise RuntimeError("Langfuse unreachable")

        def log_generation(self, **kwargs):
            raise RuntimeError("Langfuse unreachable")

    failing_bridge = LangfuseBridge(LangfuseConfig(enabled=True), client=_FailingClient())
    assert failing_bridge.start_trace(name="inv", correlation_id="c1", metadata={}) is None
    assert failing_bridge.telemetry_errors


def test_oidc_and_rbac_enforcement_for_api_and_mcp():
    verifier, priv = _make_verifier_and_key()
    now = datetime.now(timezone.utc)
    exp = int((now + timedelta(minutes=10)).timestamp())

    viewer_jwt = sign_test_rs256_jwt(
        private_key=priv,
        kid="test-k1",
        claims={
            "iss": "https://idp.example.test",
            "aud": "driftmedic-api",
            "sub": "user-viewer",
            "roles": ["viewer"],
            "exp": exp,
        },
    )
    approver_jwt = sign_test_rs256_jwt(
        private_key=priv,
        kid="test-k1",
        claims={
            "iss": "https://idp.example.test",
            "aud": "driftmedic-api",
            "sub": "user-approver",
            "roles": ["approver"],
            "exp": exp,
        },
    )

    viewer = verifier.verify_token(viewer_jwt, now_utc=now)
    approver = verifier.verify_token(approver_jwt, now_utc=now)

    authorize_principal(viewer, Permission.INCIDENT_READ)
    authorize_mcp_tool(viewer, "get_incident")
    with pytest.raises(AuthError):
        authorize_principal(viewer, Permission.REMEDIATION_APPROVE)
    with pytest.raises(AuthError):
        authorize_mcp_tool(viewer, "run_deterministic_rca")

    authorize_principal(approver, Permission.REMEDIATION_APPROVE)
    authorize_principal(approver, Permission.PR_HANDOFF)


def test_signed_audit_log_detects_tampering(tmp_path):
    path = tmp_path / "audit.jsonl"
    log = SignedAuditLog(path, hmac_key=b"test-secret-hmac-key-0001", key_id="k1")
    log.append(event_type="AUTH_OK", actor_sub="u1", details={"role": "analyst"})
    log.append(event_type="APPROVAL_GRANTED", actor_sub="u2", details={"proposal_id": "p1"})
    assert log.verify_all() == 2

    # Tamper with line 2
    lines = path.read_text(encoding="utf-8").splitlines()
    lines[1] = lines[1].replace("p1", "p2")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    with pytest.raises(AuditIntegrityError):
        log.verify_all()


def test_offline_evaluation_harness():
    edge_res = evaluate_lineage_edges(
        expected_edges={("a", "b"), ("b", "c")},
        actual_edges={("a", "b"), ("x", "y")},
    )
    assert edge_res.correct_count == 1
    assert edge_res.precision == 0.5
    assert edge_res.recall == 0.5

    rca_res = evaluate_rca_cases(
        [
            {
                "expected_leading_candidate": "cand-1",
                "expected_source_vs_transformation": "SOURCE",
                "actual_report": {
                    "leading_candidate": {"candidate_id": "cand-1"},
                    "source_vs_transformation": "SOURCE",
                },
            },
            {
                "expected_leading_candidate": None,
                "expected_source_vs_transformation": "INCONCLUSIVE",
                "actual_report": {
                    "leading_candidate": None,
                    "source_vs_transformation": "INCONCLUSIVE",
                },
            },
        ]
    )
    assert rca_res["leading_accuracy"] == 1.0
    assert rca_res["svt_accuracy"] == 1.0
    assert rca_res["inconclusive_count"] == 1

    ag_res = evaluate_agent_outcomes(
        [
            {
                "status": "COMPLETED",
                "invalid_citations": ["FAKE"],
                "tool_calls": [{"status": "OK"}, {"status": "BLOCKED"}],
            }
        ]
    )
    assert ag_res["completed_or_inconclusive"] == 1
    assert ag_res["invalid_citations_stripped"] == 1
    assert ag_res["blocked_tool_calls"] == 1

"""Stage 16.1 tests: OIDC RS256 verification, claims checks, and authenticated SoD."""

from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from analytics.execution.auth import (
    AuthError,
    OIDCConfig,
    OIDCVerifier,
    authorize_sod,
    rsa_public_key_to_jwk,
    sign_test_rs256_jwt,
)


@pytest.fixture(scope="module")
def keypair():
    priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    other_priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = rsa_public_key_to_jwk(priv.public_key(), kid="test-kid-1")
    cfg = OIDCConfig(issuer="https://idp.example.test", audience="driftmedic-api")
    return priv, other_priv, OIDCVerifier(cfg, {"keys": [jwk]})


def _claims(sub: str, roles: list[str], *, iss="https://idp.example.test", aud="driftmedic-api", offset_s=600):
    exp = int((datetime.now(timezone.utc) + timedelta(seconds=offset_s)).timestamp())
    return {"sub": sub, "iss": iss, "aud": aud, "roles": roles, "exp": exp}


def test_valid_token_and_authenticated_sod(keypair) -> None:
    priv, _, verifier = keypair
    t_sub = sign_test_rs256_jwt(private_key=priv, kid="test-kid-1", claims=_claims("u-sub", ["data_engineer"]))
    t_app = sign_test_rs256_jwt(private_key=priv, kid="test-kid-1", claims=_claims("u-app", ["senior_data_engineer"]))
    t_exe = sign_test_rs256_jwt(private_key=priv, kid="test-kid-1", claims=_claims("u-exe", ["executor"]))

    p_sub = verifier.verify_token(t_sub)
    p_app = verifier.verify_token(t_app)
    p_exe = verifier.verify_token(t_exe)
    authorize_sod(
        submitter=p_sub,
        approver=p_app,
        executor=p_exe,
        required_approver_roles=("senior_data_engineer", "data_owner"),
    )


def test_rejects_invalid_signature(keypair) -> None:
    _, other_priv, verifier = keypair
    bad = sign_test_rs256_jwt(private_key=other_priv, kid="test-kid-1", claims=_claims("u-1", ["data_owner"]))
    with pytest.raises(AuthError, match="Invalid JWT signature"):
        verifier.verify_token(bad)


def test_rejects_expired_wrong_issuer_and_wrong_audience(keypair) -> None:
    priv, _, verifier = keypair
    expired = sign_test_rs256_jwt(private_key=priv, kid="test-kid-1", claims=_claims("u-1", ["data_owner"], offset_s=-300))
    with pytest.raises(AuthError, match="expired"):
        verifier.verify_token(expired)

    wrong_iss = sign_test_rs256_jwt(private_key=priv, kid="test-kid-1", claims=_claims("u-1", ["data_owner"], iss="https://evil.test"))
    with pytest.raises(AuthError, match="issuer"):
        verifier.verify_token(wrong_iss)

    wrong_aud = sign_test_rs256_jwt(private_key=priv, kid="test-kid-1", claims=_claims("u-1", ["data_owner"], aud="other-app"))
    with pytest.raises(AuthError, match="audience"):
        verifier.verify_token(wrong_aud)


def test_rejects_unauthorized_role_and_all_self_approval_combinations(keypair) -> None:
    priv, _, verifier = keypair
    p1 = verifier.verify_token(sign_test_rs256_jwt(private_key=priv, kid="test-kid-1", claims=_claims("u-1", ["data_engineer"])))
    p2 = verifier.verify_token(sign_test_rs256_jwt(private_key=priv, kid="test-kid-1", claims=_claims("u-2", ["data_engineer"])))
    p3 = verifier.verify_token(sign_test_rs256_jwt(private_key=priv, kid="test-kid-1", claims=_claims("u-3", ["senior_data_engineer"])))

    # Unauthorized approver role
    with pytest.raises(AuthError, match="lacks required role"):
        authorize_sod(submitter=p1, approver=p2, executor=p3, required_approver_roles=("senior_data_engineer",))

    # submitter == approver
    with pytest.raises(AuthError, match="Separation-of-duties"):
        authorize_sod(submitter=p3, approver=p3, executor=p1, required_approver_roles=("senior_data_engineer",))

    # approver == executor
    with pytest.raises(AuthError, match="Separation-of-duties"):
        authorize_sod(submitter=p1, approver=p3, executor=p3, required_approver_roles=("senior_data_engineer",))

    # submitter == executor
    with pytest.raises(AuthError, match="Separation-of-duties"):
        authorize_sod(submitter=p1, approver=p3, executor=p1, required_approver_roles=("senior_data_engineer",))

    # nbf in future must fail
    future_nbf = _claims("u-1", ["data_owner"])
    future_nbf["nbf"] = int((datetime.now(timezone.utc) + timedelta(hours=2)).timestamp())
    with pytest.raises(AuthError, match="not yet valid"):
        verifier.verify_token(sign_test_rs256_jwt(private_key=priv, kid="test-kid-1", claims=future_nbf))

    # Different issuers with identical subject string are distinct identity_keys
    other_cfg = OIDCConfig(issuer="https://other-idp.example.test", audience="driftmedic-api")
    jwk = rsa_public_key_to_jwk(priv.public_key(), kid="test-kid-1")
    other_verifier = OIDCVerifier(other_cfg, {"keys": [jwk]})
    p_other = other_verifier.verify_token(
        sign_test_rs256_jwt(
            private_key=priv,
            kid="test-kid-1",
            claims=_claims("u-3", ["senior_data_engineer"], iss="https://other-idp.example.test"),
        )
    )
    assert p_other.identity_key != p3.identity_key

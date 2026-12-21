"""Stage 16.1 tests: Hash-chained and HMAC-SHA256-authenticated audit log."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from analytics.execution.audit_log import AuditIntegrityError, SignedAuditLog

TEST_KEY = b"driftmedic-offline-test-hmac-key-01"


def test_audit_log_chain_and_hmac_verification(tmp_path: Path) -> None:
    log_path = tmp_path / "audit.jsonl"
    log = SignedAuditLog(log_path, hmac_key=TEST_KEY)
    log.append(event_type="BRANCH_CREATED", actor_sub="u-exe", details={"branch_id": "br-sbx-1"})
    log.append(event_type="AUDIT_VERIFIED", actor_sub="u-exe", details={"data_modified": False})
    assert log.verify_all() == 2

    # Wrong key must fail HMAC authentication
    wrong_key_log = SignedAuditLog(log_path, hmac_key=b"wrong-test-hmac-key-9999999999")
    with pytest.raises(AuditIntegrityError, match="HMAC signature verification failed"):
        wrong_key_log.verify_all()


def test_audit_log_detects_tampering(tmp_path: Path) -> None:
    log_path = tmp_path / "audit.jsonl"
    log = SignedAuditLog(log_path, hmac_key=TEST_KEY)
    log.append(event_type="E1", actor_sub="u-1", details={"ok": True})
    log.append(event_type="E2", actor_sub="u-2", details={"ok": True})

    lines = log_path.read_text(encoding="utf-8").splitlines()
    rec = json.loads(lines[0])
    rec["details"]["ok"] = False
    lines[0] = json.dumps(rec)
    log_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    with pytest.raises(AuditIntegrityError, match="event_sha256 mismatch"):
        log.verify_all()


def test_audit_log_key_rotation_and_sequence_gap(tmp_path: Path) -> None:
    log_path = tmp_path / "rot.jsonl"
    k1 = b"driftmedic-key-v1-secret-bytes-01"
    k2 = b"driftmedic-key-v2-secret-bytes-02"
    SignedAuditLog(log_path, hmac_key=k1, key_id="k1").append(
        event_type="E1", actor_sub="u-1", details={"step": 1}
    )
    SignedAuditLog(
        log_path, hmac_key=k2, key_id="k2", verification_keyring={"k1": k1}
    ).append(event_type="E2", actor_sub="u-2", details={"step": 2})

    verifier = SignedAuditLog(
        log_path, hmac_key=k2, key_id="k2", verification_keyring={"k1": k1, "k2": k2}
    )
    assert verifier.verify_all() == 2

    # Missing k1 in keyring fails closed
    with pytest.raises(AuditIntegrityError, match="Unknown audit signing key_id 'k1'"):
        SignedAuditLog(log_path, hmac_key=k2, key_id="k2").verify_all()

    # Truncating first line triggers sequence/chain mismatch
    lines = log_path.read_text(encoding="utf-8").splitlines()
    log_path.write_text(lines[1] + "\n", encoding="utf-8")
    with pytest.raises(AuditIntegrityError, match="Sequence mismatch"):
        verifier.verify_all()

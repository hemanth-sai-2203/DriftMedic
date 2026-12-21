"""Offline tests for Official Phase 17: Branch-Verified Remediation Workflow."""

from __future__ import annotations

from typing import Any

import pytest

from analytics.branch_remediation.approval_gate import (
    ApprovalError,
    approve_proposal,
    ensure_pr_handoff_allowed,
)
from analytics.branch_remediation.github_handoff import create_draft_pr_handoff
from analytics.branch_remediation.models import (
    PatchFileChange,
    ProposalStatus,
    RemediationProposal,
    VerificationVerdict,
)
from analytics.branch_remediation.patch_validator import validate_candidate_patch
from analytics.branch_remediation.verifier import compare_dq_states, run_branch_verification
from analytics.execution.neon_client import NeonBranchClient, NeonBranchError
from analytics.fault_injection.isolation import (
    EXPECTED_NEON_PROJECT_ID,
    PROTECTED_DEV_BRANCH_ID,
    PROTECTED_PRODUCTION_BRANCH_ID,
)


class _MockNeonTransport:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def request(
        self, method: str, path: str, *, json_body: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        self.calls.append((method, path))
        if method == "POST":
            body = (json_body or {}).get("branch", {})
            return {
                "branch": {
                    "project_id": EXPECTED_NEON_PROJECT_ID,
                    "id": "br-sbx-child-001",
                    "name": body["name"],
                    "parent_id": body["parent_id"],
                    "default": False,
                    "endpoint_host": "ep-child-direct.ap-southeast-1.aws.neon.tech",
                }
            }
        return {"deleted": True}


class _MockGitHubTransport:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def post_json(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        self.calls.append((path, body))
        return {
            "number": 42,
            "html_url": "https://github.com/hemanth-sai-2203/DriftMedic/pull/42",
        }


def _valid_change() -> PatchFileChange:
    return PatchFileChange(
        relative_path="analytics/dbt/models/staging/stg_online_retail_ii.sql",
        original_content="SELECT price, quantity FROM {{ source('raw', 'online_retail_ii') }}",
        proposed_content="SELECT ROUND(price::numeric, 2) AS price, quantity FROM {{ source('raw', 'online_retail_ii') }}",
    )


def test_patch_validation_accepts_valid_sql_and_rejects_unsafe_changes():
    ok = validate_candidate_patch(
        [_valid_change()],
        expected_base_commit="abc123",
        actual_base_commit="abc123",
    )
    assert ok.valid is True
    assert ok.patch_hash
    assert ok.unified_diff

    # Path traversal rejected
    trav = validate_candidate_patch(
        [
            PatchFileChange(
                relative_path="analytics/dbt/models/../../secret.sql",
                original_content="SELECT 1",
                proposed_content="SELECT 2",
            )
        ],
        expected_base_commit="abc123",
    )
    assert trav.valid is False

    # Base commit mismatch rejected
    mismatch = validate_candidate_patch(
        [_valid_change()],
        expected_base_commit="abc123",
        actual_base_commit="zzz999",
    )
    assert mismatch.valid is False

    # Destructive SQL rejected
    destructive = validate_candidate_patch(
        [
            PatchFileChange(
                relative_path="analytics/dbt/models/staging/stg_online_retail_ii.sql",
                original_content="SELECT 1",
                proposed_content="DROP TABLE stg_online_retail_ii",
            )
        ],
        expected_base_commit="abc123",
    )
    assert destructive.valid is False
    assert destructive.destructive_findings


def test_patch_validation_flags_upstream_fault_masking():
    res = validate_candidate_patch(
        [
            PatchFileChange(
                relative_path="analytics/dbt/models/staging/stg_online_retail_ii.sql",
                original_content="SELECT price FROM {{ source('raw', 'online_retail_ii') }}",
                proposed_content="SELECT COALESCE(price, 0) AS price FROM {{ source('raw', 'online_retail_ii') }}",
            )
        ],
        expected_base_commit="abc123",
        allow_masking_warnings=False,
    )
    assert res.valid is False
    assert res.masking_warnings


def test_neon_client_rejects_production_parent():
    with pytest.raises(NeonBranchError):
        NeonBranchClient(
            approved_parent_branch_id=PROTECTED_PRODUCTION_BRANCH_ID,
            transport=_MockNeonTransport(),
        )


def test_compare_dq_states_verdicts():
    _, v_ok = compare_dq_states({"failed_rules": ["R1"]}, {"failed_rules": []})
    assert v_ok == VerificationVerdict.VERIFIED

    _, v_reg = compare_dq_states({"failed_rules": ["R1"]}, {"failed_rules": ["R2"]})
    assert v_reg == VerificationVerdict.REJECTED

    _, v_unc = compare_dq_states({"failed_rules": ["R1"]}, {"failed_rules": ["R1"]})
    assert v_unc == VerificationVerdict.INCONCLUSIVE

    _, v_mask = compare_dq_states(
        {"failed_rules": ["R1"]},
        {"failed_rules": []},
        masking_warnings=["COALESCE(col, 0) hides upstream NULLs"],
    )
    assert v_mask == VerificationVerdict.REJECTED

    _, v_err = compare_dq_states(
        {"failed_rules": ["R1"]},
        {"failed_rules": [], "dbt_status": "ERROR"},
    )
    assert v_err == VerificationVerdict.FAILED


def test_full_offline_remediation_journey_and_hash_binding():
    ch = _valid_change()
    val = validate_candidate_patch([ch], expected_base_commit="abc123")
    assert val.valid

    proposal = RemediationProposal(
        proposal_id="prop-001",
        incident_id="inc-001",
        candidate_patch_id="patch-001",
        target_repository="hemanth-sai-2203/DriftMedic",
        base_commit="abc123",
        base_branch="main",
        target_files=[ch.relative_path],
        patch_description="Round staging price to 2 decimal places",
        unified_diff=val.unified_diff,
        patch_hash=val.patch_hash,
        changed_file_hashes=val.changed_file_hashes,
        rca_hypothesis_id="cand-price-scale",
        evidence_ids=["RULE_PRICE_SCALE"],
        risk_level=val.risk_level,
        proposer_id="engineer_a",
        status=ProposalStatus.VALIDATED,
    )

    transport = _MockNeonTransport()
    neon = NeonBranchClient(
        approved_parent_branch_id=PROTECTED_DEV_BRANCH_ID,
        transport=transport,
    )
    vrun = run_branch_verification(
        run_id="vrun_001",
        proposal=proposal,
        neon_client=neon,
        execute_workload=lambda _bid: (
            {"failed_rules": ["RULE_PRICE_SCALE"]},
            {"failed_rules": [], "dbt_status": "SUCCESS"},
        ),
    )
    assert vrun.verdict == VerificationVerdict.VERIFIED
    assert vrun.branch_cleaned_up is True
    assert vrun.parent_branch_id == PROTECTED_DEV_BRANCH_ID

    # SoD violation blocked
    with pytest.raises(ApprovalError):
        approve_proposal(
            proposal=proposal,
            verification=vrun,
            approver_id="engineer_a",
            decision="APPROVED",
        )

    # Valid approval by distinct approver
    approval = approve_proposal(
        proposal=proposal,
        verification=vrun,
        approver_id="reviewer_b",
        decision="APPROVED",
    )
    assert proposal.status == ProposalStatus.APPROVED

    # Draft PR handoff succeeds via mock GitHub transport
    gh = _MockGitHubTransport()
    handoff = create_draft_pr_handoff(
        proposal=proposal,
        verification=vrun,
        approval=approval,
        source_branch="driftmedic/fix-prop-001",
        transport=gh,
    )
    assert handoff.creation_status == "CREATED"
    assert handoff.draft is True
    assert handoff.pr_number == 42
    assert proposal.status == ProposalStatus.PR_CREATED

    # Tampering with patch hash invalidates PR handoff gate
    proposal.patch_hash = "tampered-hash"
    proposal.status = ProposalStatus.APPROVED
    with pytest.raises(ApprovalError):
        ensure_pr_handoff_allowed(proposal, approval, vrun)

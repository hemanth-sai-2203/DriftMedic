"""Stage 16.2 tests: Mocked Neon disposable child-branch lifecycle and guards."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from analytics.execution.neon_client import (
    NeonBranchClient,
    NeonBranchError,
    NeonBranchRecord,
)
from analytics.fault_injection.isolation import (
    EXPECTED_NEON_PROJECT_ID,
    PROTECTED_DEV_BRANCH_ID,
    PROTECTED_PRODUCTION_BRANCH_ID,
)


class _MockTransport:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict[str, Any] | None]] = []

    def request(self, method: str, path: str, *, json_body: dict[str, Any] | None = None) -> dict[str, Any]:
        self.calls.append((method, path, json_body))
        if method == "POST":
            body = (json_body or {})["branch"]
            return {
                "branch": {
                    "project_id": EXPECTED_NEON_PROJECT_ID,
                    "id": "br-sbx-mock-001",
                    "name": body["name"],
                    "parent_id": body["parent_id"],
                    "default": False,
                    "endpoint_host": "ep-sbx-mock.example.internal",
                }
            }
        return {"deleted": True}


def test_create_verify_and_delete_disposable_branch() -> None:
    transport = _MockTransport()
    client = NeonBranchClient(transport=transport)
    br = client.create_disposable_branch(run_id="run001")
    assert br.parent_branch_id == PROTECTED_DEV_BRANCH_ID
    assert br.is_default is False
    assert br.name == "sbx_run001"

    assert client.delete_disposable_branch(br, expected_run_id="run001") is True
    assert [c[0] for c in transport.calls] == ["POST", "DELETE"]


def test_rejects_production_dev_and_uncertain_branches() -> None:
    transport = _MockTransport()
    with pytest.raises(NeonBranchError, match="production"):
        NeonBranchClient(approved_parent_branch_id=PROTECTED_PRODUCTION_BRANCH_ID, transport=transport)

    client = NeonBranchClient(transport=transport)
    prod = NeonBranchRecord(
        project_id=EXPECTED_NEON_PROJECT_ID,
        branch_id=PROTECTED_PRODUCTION_BRANCH_ID,
        name="production",
        parent_branch_id=None,
        is_default=True,
    )
    dev = NeonBranchRecord(
        project_id=EXPECTED_NEON_PROJECT_ID,
        branch_id=PROTECTED_DEV_BRANCH_ID,
        name="dev",
        parent_branch_id=PROTECTED_PRODUCTION_BRANCH_ID,
        is_default=False,
    )
    with pytest.raises(NeonBranchError, match="default"):
        client.validate_execution_target(prod)
    with pytest.raises(NeonBranchError, match="protected"):
        client.validate_execution_target(dev)

    # Uncertain/mismatched branch must NOT be deleted
    sbx = client.create_disposable_branch(run_id="runA")
    with pytest.raises(NeonBranchError, match="uncertain branch"):
        client.delete_disposable_branch(sbx, expected_run_id="runB")

"""Pluggable SandboxAdapter protocol for Phase 15+.

Only Option A (OfflineFixtureSandboxAdapter) is implemented in Phase 15.
Neon child-branch and local database adapters are deferred to Phase 16+.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from analytics.remediation.models import Recommendation
from analytics.sandbox.models import ValidationDelta


@runtime_checkable
class SandboxAdapter(Protocol):
    """Minimal contract every future sandbox execution backend must satisfy."""

    adapter_name: str

    def validate_target(self, target_dir: Path) -> Path:
        """Ensure target workspace is isolated and outside all protected paths."""
        ...

    def snapshot_pre_state(self, *, workspace_dir: Path, rec: Recommendation) -> dict[str, Any]:
        """Capture immutable read-only baseline fingerprint and pre-check state."""
        ...

    def execute_audit(
        self,
        *,
        workspace_dir: Path,
        rec: Recommendation,
        pre_state: dict[str, Any],
    ) -> dict[str, Any]:
        """Execute a strictly non-mutating audit verification inside the workspace."""
        ...

    def verify_post_state(
        self,
        *,
        workspace_dir: Path,
        rec: Recommendation,
        pre_state: dict[str, Any],
        audit_output: dict[str, Any],
    ) -> ValidationDelta:
        """Assert zero mutation and return structured before/after ValidationDelta."""
        ...

    def cleanup_workspace(self, workspace_dir: Path) -> None:
        """Safely remove only ownership-marked disposable sandbox workspaces."""
        ...

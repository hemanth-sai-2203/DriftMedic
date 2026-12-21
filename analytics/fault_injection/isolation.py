"""Strict isolation guards, baseline fingerprinting, and safe workspace cleanup."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
from pathlib import Path
from typing import Any

from analytics.fault_injection.catalogue import canonical_sha256
from analytics.fault_injection.models import IsolationContext, IsolationError, ScenarioDefinition

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_BASELINE_DIR = REPO_ROOT / "data" / "processed" / "raw" / "online_retail_ii"
DEFAULT_WORKBOOK_PATH = REPO_ROOT / "data" / "raw" / "online_retail_II.xlsx"
DEFAULT_FAULT_LAB_ROOT = REPO_ROOT / "data" / "processed" / "fault_lab"

EXPECTED_NEON_PROJECT_ID = "solitary-sound-80302801"
PROTECTED_PRODUCTION_BRANCH_ID = "br-icy-shape-birw1my5"
PROTECTED_DEV_BRANCH_ID = "br-muddy-flower-bi2kleeb"

OWNERSHIP_MARKER_FILENAME = ".driftmedic_fault_lab_workspace.json"

PROTECTED_PATHS = (
    REPO_ROOT / "data" / "raw",
    REPO_ROOT / "data" / "processed" / "raw",
    REPO_ROOT / "analytics" / "config",
    REPO_ROOT / "analytics" / "dbt",
    REPO_ROOT / "infrastructure" / "postgres",
    REPO_ROOT / "docs",
)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _is_relative_to(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
        return True
    except ValueError:
        return False


def compute_baseline_fingerprint(baseline_dir: Path) -> dict[str, Any]:
    """Compute a deterministic SHA-256 fingerprint over an immutable baseline directory."""
    resolved_dir = baseline_dir.resolve()
    if not resolved_dir.is_dir():
        raise IsolationError(f"Baseline directory does not exist: {resolved_dir}")

    file_records: list[dict[str, Any]] = []
    for p in sorted(resolved_dir.iterdir(), key=lambda item: item.name):
        if p.is_symlink():
            raise IsolationError(f"Symlink detected inside baseline directory: {p}")
        if p.is_file():
            file_records.append(
                {
                    "filename": p.name,
                    "size_bytes": p.stat().st_size,
                    "sha256": sha256_file(p),
                }
            )

    if not file_records:
        raise IsolationError(f"Baseline directory contains no files: {resolved_dir}")

    manifest_sha = next(
        (rec["sha256"] for rec in file_records if rec["filename"] == "manifest.json"),
        None,
    )
    workbook_sha = None
    manifest_file = resolved_dir / "manifest.json"
    if manifest_file.is_file():
        try:
            manifest_data = json.loads(manifest_file.read_text(encoding="utf-8"))
            workbook_sha = manifest_data.get("source", {}).get("sha256")
        except (json.JSONDecodeError, OSError):
            workbook_sha = None

    return {
        "baseline_dir": str(resolved_dir),
        "workbook_sha256": workbook_sha,
        "manifest_sha256": manifest_sha,
        "files": file_records,
        "aggregate_sha256": canonical_sha256(file_records),
    }


def verify_neon_branch_policy(
    *,
    execution_backend: str = "offline_fixture",
    target_branch_id: str | None = None,
    target_database: str | None = None,
    neon_config_path: Path = REPO_ROOT / ".neon",
) -> dict[str, Any]:
    """Verify Neon project context and reject any write against production or clean dev."""
    if neon_config_path.is_file():
        try:
            neon_data = json.loads(neon_config_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            raise IsolationError(f"Failed reading .neon config: {exc}") from exc
        proj_id = neon_data.get("projectId")
        if proj_id and proj_id != EXPECTED_NEON_PROJECT_ID:
            raise IsolationError(
                f"Neon projectId mismatch: expected '{EXPECTED_NEON_PROJECT_ID}', found '{proj_id}'."
            )

    if execution_backend == "offline_fixture":
        return {
            "backend": "offline_fixture",
            "neon_network_used": False,
            "protected_branches_untouched": [
                PROTECTED_PRODUCTION_BRANCH_ID,
                PROTECTED_DEV_BRANCH_ID,
            ],
        }

    # Guard for future Neon disposable child-branch backend
    if target_branch_id in {PROTECTED_PRODUCTION_BRANCH_ID, PROTECTED_DEV_BRANCH_ID, "production", "dev"}:
        raise IsolationError(
            f"Forbidden target branch '{target_branch_id}': cannot inject faults into production or clean dev."
        )
    if target_database in {"driftmedic_dev", "neondb"} and not target_branch_id:
        raise IsolationError("Neon child-branch execution requires an explicit disposable child branch ID.")
    raise IsolationError(
        f"Execution backend '{execution_backend}' is not active in Phase 10 offline mode."
    )


class IsolationManager:
    """Manages protected-path enforcement, disposable workspaces, and safe cleanup."""

    def __init__(
        self,
        *,
        fault_lab_root: Path = DEFAULT_FAULT_LAB_ROOT,
        baseline_dir: Path = DEFAULT_BASELINE_DIR,
    ) -> None:
        self.fault_lab_root = Path(fault_lab_root)
        self.baseline_dir = Path(baseline_dir)

    def assert_path_not_protected(self, candidate: Path) -> Path:
        if ".." in candidate.parts:
            raise IsolationError(f"Path traversal ('..') is forbidden: {candidate}")
        if candidate.is_symlink():
            raise IsolationError(f"Symlink target is forbidden for workspace/output operations: {candidate}")

        resolved = candidate.resolve()
        for protected in PROTECTED_PATHS:
            prot_resolved = protected.resolve()
            if resolved == prot_resolved or _is_relative_to(resolved, prot_resolved):
                raise IsolationError(
                    f"Refusing write/delete inside protected path '{prot_resolved}': {resolved}"
                )
        if resolved == REPO_ROOT.resolve():
            raise IsolationError(f"Refusing workspace directly at repository root: {resolved}")
        return resolved

    def _validate_workspace_root(self, root: Path) -> Path:
        resolved_root = self.assert_path_not_protected(root)
        temp_base = Path(tempfile.gettempdir()).resolve()
        lab_base = self.fault_lab_root.resolve()
        if not (
            resolved_root == lab_base
            or _is_relative_to(resolved_root, lab_base)
            or _is_relative_to(resolved_root, temp_base)
        ):
            raise IsolationError(
                f"Workspace root '{resolved_root}' must reside inside '{lab_base}' or OS temp '{temp_base}'."
            )
        return resolved_root

    def create_workspace(
        self,
        *,
        run_id: str,
        scenario: ScenarioDefinition,
        execution_backend: str = "offline_fixture",
        retain_artifacts: bool = True,
        artifacts_root: Path | None = None,
    ) -> IsolationContext:
        if not run_id or any(sep in run_id for sep in ("/", "\\", "..")):
            raise IsolationError(f"Unsafe run_id: '{run_id}'")

        isolation_req = scenario.isolation_requirement
        if isolation_req.get("isolated_branch_or_copy_only") is not True:
            raise IsolationError(f"Scenario {scenario.scenario_id} lacks isolated_branch_or_copy_only=true.")
        if isolation_req.get("mutates_production_or_clean_dev") is not False:
            raise IsolationError(f"Scenario {scenario.scenario_id} must set mutates_production_or_clean_dev=false.")

        verify_neon_branch_policy(execution_backend=execution_backend)
        baseline_fp = compute_baseline_fingerprint(self.baseline_dir)

        base_root = self._validate_workspace_root(artifacts_root or self.fault_lab_root)
        base_root.mkdir(parents=True, exist_ok=True)

        run_dir = self.assert_path_not_protected(base_root / "runs" / run_id)
        if run_dir.exists():
            raise IsolationError(f"Duplicate execution run_id workspace already exists: {run_dir}")

        workspace_dir = run_dir / "workspace"
        artifacts_dir = run_dir / "artifacts"
        workspace_dir.mkdir(parents=True, exist_ok=False)
        artifacts_dir.mkdir(parents=True, exist_ok=False)

        marker_path = workspace_dir / OWNERSHIP_MARKER_FILENAME
        marker_payload = {
            "framework": "driftmedic.fault_injection",
            "run_id": run_id,
            "scenario_id": scenario.scenario_id,
            "workspace_dir": str(workspace_dir.resolve()),
        }
        marker_path.write_text(json.dumps(marker_payload, indent=2), encoding="utf-8")

        return IsolationContext(
            run_id=run_id,
            workspace_dir=workspace_dir.resolve(),
            artifacts_dir=artifacts_dir.resolve(),
            baseline_dir=self.baseline_dir.resolve(),
            baseline_fingerprint=baseline_fp,
            execution_backend=execution_backend,
            retain_artifacts=retain_artifacts,
            ownership_marker_path=marker_path.resolve(),
        )

    def verify_baseline_unchanged(self, context: IsolationContext) -> dict[str, Any]:
        """Re-compute baseline fingerprint and assert exact equality with pre-run state."""
        current_fp = compute_baseline_fingerprint(context.baseline_dir)
        if current_fp["aggregate_sha256"] != context.baseline_fingerprint["aggregate_sha256"]:
            raise IsolationError(
                "Baseline integrity violation: baseline directory changed during execution!"
            )
        return {
            "baseline_unchanged": True,
            "pre_aggregate_sha256": context.baseline_fingerprint["aggregate_sha256"],
            "post_aggregate_sha256": current_fp["aggregate_sha256"],
        }

    def cleanup_workspace(self, workspace_dir: Path) -> None:
        """Delete only framework-owned disposable workspaces with verified marker."""
        resolved = self.assert_path_not_protected(workspace_dir)
        if not resolved.exists():
            return
        if not resolved.is_dir():
            raise IsolationError(f"Expected workspace directory, got file: {resolved}")

        marker = resolved / OWNERSHIP_MARKER_FILENAME
        if not marker.is_file() or marker.is_symlink():
            raise IsolationError(
                f"Refusing cleanup: missing framework ownership marker in '{resolved}'."
            )
        try:
            marker_data = json.loads(marker.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            raise IsolationError(f"Corrupt workspace ownership marker in '{resolved}': {exc}") from exc

        if marker_data.get("framework") != "driftmedic.fault_injection":
            raise IsolationError(f"Refusing cleanup: invalid framework ownership marker in '{resolved}'.")
        if Path(marker_data.get("workspace_dir", "")).resolve() != resolved:
            raise IsolationError(f"Refusing cleanup: workspace path mismatch in marker '{resolved}'.")

        shutil.rmtree(resolved)
        if resolved.exists():
            raise IsolationError(f"Failed cleanup: workspace still exists at '{resolved}'.")

"""Before/after verification pipeline on an isolated disposable Neon child branch.

Reuses `analytics.execution.neon_client.NeonBranchClient` for fail-closed branch
creation, targeting validation, and identity-safe cleanup.
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path, PurePosixPath
from typing import Any, Callable

from analytics.branch_remediation import BRANCH_VERIFICATION_LIVE_ENABLED
from analytics.branch_remediation.models import (
    DQComparison,
    PatchFileChange,
    ProposalStatus,
    RemediationProposal,
    VerificationRun,
    VerificationVerdict,
)
from analytics.branch_remediation.patch_validator import DEFAULT_ALLOWED_PREFIXES
from analytics.execution.neon_client import NeonBranchClient, NeonBranchError, NeonBranchRecord
from analytics.observability.logging import redact_string

ALLOWED_DBT_SUBCOMMANDS = frozenset({"compile", "run", "test"})


def prepare_isolated_dbt_workspace(
    *,
    repo_root: Path,
    changes: list[PatchFileChange],
    allowed_prefixes: tuple[str, ...] = DEFAULT_ALLOWED_PREFIXES,
) -> Path:
    """Copy `analytics/dbt` to a disposable temp directory and apply ONLY validated SQL patches.

    Never writes inside the source repository. Caller must remove the returned directory.
    """
    source_dbt = (repo_root / "analytics" / "dbt").resolve()
    if not (source_dbt / "dbt_project.yml").is_file():
        raise RuntimeError(f"Source dbt project not found at '{source_dbt}'.")

    temp_root = Path(tempfile.mkdtemp(prefix="driftmedic_verify_"))
    target_dbt = temp_root / "analytics" / "dbt"
    target_dbt.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(
        source_dbt,
        target_dbt,
        ignore=shutil.ignore_patterns(".venv", "target", "logs", "profiles.yml", "*.pyc", "__pycache__"),
    )
    resolved_temp = temp_root.resolve()
    for ch in changes:
        norm = ch.relative_path.replace("\\", "/").strip()
        if (
            not norm
            or norm.startswith("/")
            or ":" in norm
            or ".." in PurePosixPath(norm).parts
            or not any(norm.startswith(p) for p in allowed_prefixes)
        ):
            shutil.rmtree(resolved_temp, ignore_errors=True)
            raise RuntimeError(f"Refusing to apply disallowed path '{ch.relative_path}' in isolated workspace.")
        dest = (resolved_temp / norm).resolve()
        dest.relative_to(resolved_temp)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(ch.proposed_content, encoding="utf-8")
    return resolved_temp


def run_allowlisted_dbt_command(
    *,
    dbt_executable: str,
    subcommand: str,
    project_dir: Path,
    profiles_dir: Path,
    selectors: list[str],
    env: dict[str, str],
    timeout_seconds: float = 120.0,
) -> dict[str, Any]:
    """Execute an allowlisted dbt command without `shell=True`, enforcing timeout and log redaction."""
    if subcommand not in ALLOWED_DBT_SUBCOMMANDS:
        raise ValueError(f"Disallowed dbt subcommand '{subcommand}'.")
    cmd = [
        dbt_executable,
        subcommand,
        "--project-dir",
        str(project_dir),
        "--profiles-dir",
        str(profiles_dir),
    ]
    if selectors:
        cmd.append("--select")
        cmd.extend(selectors)
    try:
        proc = subprocess.run(
            cmd,
            shell=False,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            env=env,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        out_raw = exc.stdout.decode("utf-8", errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        err_raw = exc.stderr.decode("utf-8", errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        return {
            "command": [subcommand, *selectors],
            "returncode": -1,
            "status": "ERROR",
            "timed_out": True,
            "stdout_tail": redact_string(out_raw[-2000:]),
            "stderr_tail": redact_string((err_raw[-1800:] + f"\nCommand timed out after {timeout_seconds}s.").strip()),
        }
    except OSError as exc:
        return {
            "command": [subcommand, *selectors],
            "returncode": -1,
            "status": "ERROR",
            "stdout_tail": "",
            "stderr_tail": redact_string(f"Failed to execute dbt binary: {exc}"),
        }
    return {
        "command": [subcommand, *selectors],
        "returncode": proc.returncode,
        "status": "SUCCESS" if proc.returncode == 0 else "ERROR",
        "stdout_tail": redact_string(proc.stdout[-2000:]),
        "stderr_tail": redact_string(proc.stderr[-2000:]),
    }


def compare_dq_states(
    before_state: dict[str, Any],
    after_state: dict[str, Any],
    *,
    masking_warnings: list[str] | None = None,
) -> tuple[DQComparison, VerificationVerdict]:
    """Compare before/after DQ states without rewarding masked source faults."""
    before_failed = set(before_state.get("failed_rules", []))
    after_failed = set(after_state.get("failed_rules", []))

    resolved = sorted(before_failed - after_failed)
    new_reg = sorted(after_failed - before_failed)
    unchanged = sorted(before_failed & after_failed)
    source_masked = bool(masking_warnings)

    comp = DQComparison(
        before_failures=len(before_failed),
        after_failures=len(after_failed),
        new_regressions=len(new_reg),
        resolved_target_failures=len(resolved),
        unchanged_failures=len(unchanged),
        source_fault_masked=source_masked,
        warnings=list(masking_warnings or []),
    )

    if after_state.get("dbt_status") == "ERROR" or after_state.get("dq_status") == "ERROR":
        return comp, VerificationVerdict.FAILED
    if source_masked:
        return comp, VerificationVerdict.REJECTED
    if new_reg:
        return comp, VerificationVerdict.REJECTED
    if not resolved and unchanged:
        return comp, VerificationVerdict.INCONCLUSIVE
    if resolved and not new_reg and not unchanged:
        return comp, VerificationVerdict.VERIFIED
    if resolved and unchanged:
        return comp, VerificationVerdict.VERIFIED_WITH_WARNINGS
    return comp, VerificationVerdict.INCONCLUSIVE


def run_branch_verification(
    *,
    run_id: str,
    proposal: RemediationProposal,
    neon_client: NeonBranchClient,
    execute_workload: Callable[[str], tuple[dict[str, Any], dict[str, Any]]] | None = None,
    execute_branch_workload: Callable[[NeonBranchRecord, NeonBranchClient], tuple[dict[str, Any], dict[str, Any]]] | None = None,
    masking_warnings: list[str] | None = None,
    live_enabled: bool = BRANCH_VERIFICATION_LIVE_ENABLED,
) -> VerificationRun:
    """Run controlled before/after verification on a disposable child branch.

    In offline mode (`live_enabled=False`), callers pass a mock-transport
    `NeonBranchClient` and simulated `execute_workload(branch_id)` or
    `execute_branch_workload(branch, neon_client)`.
    """
    if execute_workload is None and execute_branch_workload is None:
        raise ValueError("Either execute_workload or execute_branch_workload must be provided.")
    if proposal.status != ProposalStatus.VALIDATED:
        return VerificationRun(
            run_id=run_id,
            proposal_id=proposal.proposal_id,
            disposable_branch_id=None,
            parent_branch_id=neon_client.approved_parent_branch_id,
            base_commit=proposal.base_commit,
            patch_hash=proposal.patch_hash,
            before_state={},
            after_state={},
            dq_comparison=None,
            verdict=VerificationVerdict.REJECTED,
            diagnostics=[f"Proposal status must be VALIDATED before verification; got {proposal.status.value}."],
            branch_cleaned_up=False,
            live_mode=live_enabled,
        )

    branch = None
    cleaned = False
    diagnostics: list[str] = []
    before_state: dict[str, Any] = {}
    after_state: dict[str, Any] = {}
    comparison: DQComparison | None = None
    verdict = VerificationVerdict.FAILED

    try:
        branch = neon_client.create_disposable_branch(run_id=run_id)
        neon_client.validate_execution_target(branch)
        if execute_branch_workload is not None:
            before_state, after_state = execute_branch_workload(branch, neon_client)
        else:
            assert execute_workload is not None
            before_state, after_state = execute_workload(branch.branch_id)
        comparison, verdict = compare_dq_states(
            before_state,
            after_state,
            masking_warnings=masking_warnings,
        )
        diagnostics.append(f"Verification verdict: {verdict.value}.")
    except NeonBranchError as exc:
        diagnostics.append(f"Neon branch policy error: {redact_string(str(exc))}")
        verdict = VerificationVerdict.FAILED
    except Exception as exc:
        diagnostics.append(f"Verification execution error: {redact_string(str(exc))}")
        verdict = VerificationVerdict.FAILED
    finally:
        if branch is not None:
            try:
                cleaned = neon_client.delete_disposable_branch(branch, expected_run_id=run_id)
            except NeonBranchError as exc:
                diagnostics.append(f"Branch cleanup failed: {redact_string(str(exc))}")
                cleaned = False

    return VerificationRun(
        run_id=run_id,
        proposal_id=proposal.proposal_id,
        disposable_branch_id=branch.branch_id if branch else None,
        parent_branch_id=neon_client.approved_parent_branch_id,
        base_commit=proposal.base_commit,
        patch_hash=proposal.patch_hash,
        before_state=before_state,
        after_state=after_state,
        dq_comparison=comparison,
        verdict=verdict,
        diagnostics=diagnostics,
        branch_cleaned_up=cleaned,
        live_mode=live_enabled,
    )

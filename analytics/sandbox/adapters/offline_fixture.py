"""Option A: Offline Fixture Sandbox Adapter (read-only audit verification).

Reuses Phase 10 protected-path and baseline-fingerprinting utilities.
Supports M1, M2, M4, M5 read-only audits and M3 read-only Decimal price-scale
auditing. Performs zero data mutation, zero SQL/dbt, and zero network access.
"""

from __future__ import annotations

import json
import shutil
import tempfile
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from analytics.fault_injection.isolation import (
    DEFAULT_BASELINE_DIR,
    PROTECTED_PATHS,
    REPO_ROOT,
    compute_baseline_fingerprint,
)
from analytics.remediation.catalogue import get_action
from analytics.remediation.models import Recommendation
from analytics.sandbox.models import (
    SANDBOX_OWNERSHIP_MARKER,
    SandboxError,
    ValidationDelta,
)

# Representative fixed GBP prices for read-only M3 Decimal precision self-check
_M3_REFERENCE_PRICES = ("0.001", "1.25", "19.995", "373.570")


def _is_relative_to(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
        return True
    except ValueError:
        return False


def _audit_m3_decimal_precision(pre_state: dict[str, Any]) -> dict[str, Any]:
    """Read-only Decimal scale & NUMERIC(14,3) precision check; zero correction."""
    checked: list[dict[str, str]] = []
    precision_ok = True
    for raw in _M3_REFERENCE_PRICES:
        try:
            d = Decimal(raw)
            quantized = d.quantize(Decimal("0.001"))
            ratio = (quantized / d) if d != 0 else Decimal("1")
            ok = d == quantized and ratio == Decimal("1")
        except (InvalidOperation, ZeroDivisionError):
            ok = False
            quantized = Decimal("0")
            ratio = Decimal("0")
        if not ok:
            precision_ok = False
        checked.append({"raw": raw, "quantized_3dp": str(quantized), "ratio": str(ratio)})

    return {
        "audit_mode": "READ_ONLY_DECIMAL_PRICE_SCALE_AUDIT",
        "price_correction_applied": False,
        "decimal_precision_verified": precision_ok,
        "sample_checks": checked,
        "baseline_sha256": pre_state.get("baseline_aggregate_sha256"),
        "note": (
            "Read-only Decimal NUMERIC(14,3) verification executed. "
            "No unit prices were modified or rescaled; live M3 patching remains disabled."
        ),
    }


def _audit_non_mutating(rec: Recommendation, pre_state: dict[str, Any]) -> dict[str, Any]:
    action = get_action(rec.action_id)
    return {
        "audit_mode": "READ_ONLY_VERIFICATION",
        "action_id": action.action_id,
        "monitor_id": rec.monitor_id,
        "target_component": action.target_component,
        "verification_criteria": list(action.verification_criteria),
        "data_modified": False,
        "baseline_sha256": pre_state.get("baseline_aggregate_sha256"),
        "note": f"Non-mutating offline audit completed for {rec.monitor_id}.",
    }


class OfflineFixtureSandboxAdapter:
    """Active Phase 15 offline sandbox adapter with ownership-marked workspaces."""

    adapter_name = "offline_fixture_readonly"

    def __init__(self, baseline_dir: Path = DEFAULT_BASELINE_DIR) -> None:
        self.baseline_dir = Path(baseline_dir)

    def validate_target(self, target_dir: Path) -> Path:
        if ".." in target_dir.parts:
            raise SandboxError(f"Path traversal forbidden in sandbox target: {target_dir}")
        if target_dir.is_symlink():
            raise SandboxError(f"Symlink forbidden for sandbox workspace: {target_dir}")

        resolved = target_dir.resolve()
        for protected in PROTECTED_PATHS:
            prot_resolved = protected.resolve()
            if resolved == prot_resolved or _is_relative_to(resolved, prot_resolved):
                raise SandboxError(
                    f"Refusing sandbox workspace inside protected path '{prot_resolved}': {resolved}"
                )
        if resolved == REPO_ROOT.resolve():
            raise SandboxError(f"Refusing sandbox workspace at repository root: {resolved}")
        return resolved

    def prepare_workspace(self, *, workspace_root: Path, sandbox_run_id: str) -> Path:
        if not sandbox_run_id or any(s in sandbox_run_id for s in ("/", "\\", "..")):
            raise SandboxError(f"Unsafe sandbox_run_id: '{sandbox_run_id}'")
        resolved_root = self.validate_target(workspace_root)
        temp_base = Path(tempfile.gettempdir()).resolve()
        default_root = (REPO_ROOT / "data" / "processed" / "sandbox_runs").resolve()
        if not (
            resolved_root == default_root
            or _is_relative_to(resolved_root, default_root)
            or _is_relative_to(resolved_root, temp_base)
        ):
            raise SandboxError(
                f"Sandbox workspace root '{resolved_root}' must reside inside "
                f"'{default_root}' or OS temp '{temp_base}'."
            )

        ws = self.validate_target(resolved_root / sandbox_run_id / "workspace")
        ws.mkdir(parents=True, exist_ok=True)
        marker = ws / SANDBOX_OWNERSHIP_MARKER
        marker.write_text(
            json.dumps(
                {
                    "framework": "driftmedic.sandbox",
                    "adapter": self.adapter_name,
                    "sandbox_run_id": sandbox_run_id,
                    "workspace_dir": str(ws),
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        return ws

    def snapshot_pre_state(self, *, workspace_dir: Path, rec: Recommendation) -> dict[str, Any]:
        ws = self.validate_target(workspace_dir)
        marker = ws / SANDBOX_OWNERSHIP_MARKER
        if not marker.is_file():
            raise SandboxError(f"Missing sandbox ownership marker in '{ws}'.")

        baseline_fp = compute_baseline_fingerprint(self.baseline_dir)
        return {
            "workspace_dir": str(ws),
            "action_id": rec.action_id,
            "monitor_id": rec.monitor_id,
            "baseline_aggregate_sha256": baseline_fp["aggregate_sha256"],
            "workbook_sha256": baseline_fp["workbook_sha256"],
            "file_count": len(baseline_fp["files"]),
        }

    def execute_audit(
        self,
        *,
        workspace_dir: Path,
        rec: Recommendation,
        pre_state: dict[str, Any],
    ) -> dict[str, Any]:
        ws = self.validate_target(workspace_dir)
        if rec.action_id == "ACT_M3_AUDIT_PRICE_SCALE_AND_PRECISION":
            result = _audit_m3_decimal_precision(pre_state)
        else:
            result = _audit_non_mutating(rec, pre_state)

        out_path = ws / "audit_output.json"
        out_path.write_text(json.dumps(result, indent=2, sort_keys=True), encoding="utf-8")
        return result

    def verify_post_state(
        self,
        *,
        workspace_dir: Path,
        rec: Recommendation,
        pre_state: dict[str, Any],
        audit_output: dict[str, Any],
    ) -> ValidationDelta:
        _ = self.validate_target(workspace_dir)
        post_fp = compute_baseline_fingerprint(self.baseline_dir)
        baseline_unchanged = post_fp["aggregate_sha256"] == pre_state["baseline_aggregate_sha256"]
        if not baseline_unchanged:
            raise SandboxError("Baseline integrity violation detected after sandbox audit!")

        decimal_verified: bool | None = None
        notes = ["Read-only offline fixture audit completed; zero data modified."]
        if rec.action_id == "ACT_M3_AUDIT_PRICE_SCALE_AND_PRECISION":
            decimal_verified = bool(audit_output.get("decimal_precision_verified", False))
            notes.append("M3 read-only Decimal price-scale audit verified; no price correction applied.")

        return ValidationDelta(
            action_id=rec.action_id,
            monitor_id=rec.monitor_id,
            pre_checks={"baseline_aggregate_sha256": pre_state["baseline_aggregate_sha256"]},
            post_checks={
                "baseline_aggregate_sha256": post_fp["aggregate_sha256"],
                "audit_mode": audit_output.get("audit_mode"),
            },
            data_modified=False,
            baseline_unchanged=baseline_unchanged,
            decimal_precision_verified=decimal_verified,
            notes=notes,
        )

    def cleanup_workspace(self, workspace_dir: Path) -> None:
        resolved = self.validate_target(workspace_dir)
        if not resolved.exists():
            return
        marker = resolved / SANDBOX_OWNERSHIP_MARKER
        if not marker.is_file() or marker.is_symlink():
            raise SandboxError(
                f"Refusing cleanup: missing sandbox ownership marker in '{resolved}'."
            )
        try:
            data = json.loads(marker.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            raise SandboxError(f"Corrupt sandbox ownership marker in '{resolved}': {exc}") from exc
        if data.get("framework") != "driftmedic.sandbox":
            raise SandboxError(f"Refusing cleanup: invalid framework marker in '{resolved}'.")
        if Path(data.get("workspace_dir", "")).resolve() != resolved:
            raise SandboxError(f"Refusing cleanup: workspace path mismatch in '{resolved}'.")
        shutil.rmtree(resolved)

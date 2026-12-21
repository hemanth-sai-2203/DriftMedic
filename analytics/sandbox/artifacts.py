"""Unified artifact bundle manager linking Phase 12 -> 13 -> 14 JSON reports.

Explicitly distinguishes SHA-256 checksum integrity (detects accidental drift
or stale inputs) from authenticated tamper protection (requires external HMAC/PKI).
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from analytics.anomaly_detection.reports import AnomalyReportManager
from analytics.fault_injection.isolation import REPO_ROOT, sha256_file
from analytics.fault_injection.manifests import write_deterministic_json
from analytics.remediation.reports import RemediationReportManager
from analytics.root_cause.reports import RootCauseReportManager
from analytics.sandbox.models import ArtifactBundleManifest, ArtifactRef, SandboxError

DEFAULT_SANDBOX_ROOT = REPO_ROOT / "data" / "processed" / "sandbox_runs"

CHECKSUM_INTEGRITY_NOTE = (
    "SHA-256 checksums verify file consistency and detect accidental modification "
    "or stale upstream inputs. They do NOT constitute authenticated tamper protection "
    "(no HMAC key, digital signature, or immutable remote store is used in Phase 15)."
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _load_json(path: Path, label: str) -> dict[str, Any]:
    if not path.is_file():
        raise SandboxError(f"{label} artifact not found: '{path}'.")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        raise SandboxError(f"Malformed {label} JSON '{path}': {exc}") from exc


def _build_ref(phase: str, artifact_id: str, path: Path) -> ArtifactRef:
    resolved = path.resolve()
    return ArtifactRef(
        phase=phase,
        artifact_id=artifact_id,
        path=str(resolved),
        sha256=sha256_file(resolved),
        size_bytes=resolved.stat().st_size,
    )


def compute_bundle_id(eval_sha: str, inv_sha: str, plan_sha: str) -> str:
    digest = hashlib.sha256(f"{eval_sha}:{inv_sha}:{plan_sha}".encode("utf-8")).hexdigest()[:16]
    return f"bnd_{digest}"


class ArtifactBundleManager:
    """Creates and verifies deterministic upstream artifact bundles."""

    def __init__(self, sandbox_root: Path = DEFAULT_SANDBOX_ROOT) -> None:
        self.sandbox_root = Path(sandbox_root)

    def create_bundle(
        self,
        *,
        evaluation_path: Path,
        investigation_path: Path,
        remediation_plan_path: Path,
        output_path: Path | None = None,
    ) -> tuple[ArtifactBundleManifest, Path]:
        eval_p = Path(evaluation_path).resolve()
        inv_p = Path(investigation_path).resolve()
        plan_p = Path(remediation_plan_path).resolve()

        eval_data = _load_json(eval_p, "Phase 12 evaluation")
        inv_data = _load_json(inv_p, "Phase 13 investigation")
        plan_data = _load_json(plan_p, "Phase 14 remediation plan")

        try:
            AnomalyReportManager.validate_schema(eval_data)
            RootCauseReportManager.validate_schema(inv_data)
            RemediationReportManager.validate_schema(plan_data)
        except Exception as exc:
            raise SandboxError(f"Upstream schema validation failed: {exc}") from exc

        # Cross-phase linkage checks
        if inv_data["source_evaluation_id"] != eval_data["evaluation_id"]:
            raise SandboxError(
                f"Investigation '{inv_data['investigation_id']}' references evaluation "
                f"'{inv_data['source_evaluation_id']}', expected '{eval_data['evaluation_id']}'."
            )
        if plan_data["source_investigation_id"] != inv_data["investigation_id"]:
            raise SandboxError(
                f"Remediation plan '{plan_data['plan_id']}' references investigation "
                f"'{plan_data['source_investigation_id']}', expected '{inv_data['investigation_id']}'."
            )
        if plan_data["source_evaluation_id"] != eval_data["evaluation_id"]:
            raise SandboxError(
                f"Remediation plan '{plan_data['plan_id']}' references evaluation "
                f"'{plan_data['source_evaluation_id']}', expected '{eval_data['evaluation_id']}'."
            )

        # Fingerprint consistency across all three phases
        ds_fps = {
            eval_data["dataset_fingerprint"],
            inv_data["dataset_fingerprint"],
            plan_data["dataset_fingerprint"],
        }
        if len(ds_fps) != 1:
            raise SandboxError(f"Dataset fingerprint mismatch across phases: {sorted(ds_fps)}")

        cal_fps = {
            eval_data["calibration_fingerprint"],
            inv_data["calibration_fingerprint"],
            plan_data["calibration_fingerprint"],
        }
        if len(cal_fps) != 1:
            raise SandboxError(f"Calibration fingerprint mismatch across phases: {sorted(cal_fps)}")

        eval_ref = _build_ref("phase12", eval_data["evaluation_id"], eval_p)
        inv_ref = _build_ref("phase13", inv_data["investigation_id"], inv_p)
        plan_ref = _build_ref("phase14", plan_data["plan_id"], plan_p)

        bundle_id = compute_bundle_id(eval_ref.sha256, inv_ref.sha256, plan_ref.sha256)
        manifest = ArtifactBundleManifest(
            bundle_id=bundle_id,
            evaluation_ref=eval_ref,
            investigation_ref=inv_ref,
            remediation_plan_ref=plan_ref,
            dataset_fingerprint=next(iter(ds_fps)),
            calibration_fingerprint=next(iter(cal_fps)),
            checksum_integrity_note=CHECKSUM_INTEGRITY_NOTE,
            created_at_utc=_utc_now(),
        )

        target = Path(output_path) if output_path else self.sandbox_root / "bundles" / f"{bundle_id}.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        write_deterministic_json(target, manifest.to_dict())
        return manifest, target.resolve()

    def verify_bundle(self, bundle_path: Path) -> ArtifactBundleManifest:
        """Load bundle manifest and re-verify SHA-256 checksums of all upstream files."""
        bp = Path(bundle_path)
        data = _load_json(bp, "artifact bundle")
        required = (
            "bundle_id",
            "evaluation_ref",
            "investigation_ref",
            "remediation_plan_ref",
            "dataset_fingerprint",
            "calibration_fingerprint",
            "checksum_integrity_note",
            "created_at_utc",
        )
        missing = [k for k in required if k not in data]
        if missing:
            raise SandboxError(f"Artifact bundle missing required fields: {missing}")

        refs: list[ArtifactRef] = []
        for key in ("evaluation_ref", "investigation_ref", "remediation_plan_ref"):
            raw = data[key]
            ref = ArtifactRef(
                phase=raw["phase"],
                artifact_id=raw["artifact_id"],
                path=raw["path"],
                sha256=raw["sha256"],
                size_bytes=int(raw["size_bytes"]),
            )
            fp = Path(ref.path)
            if not fp.is_file():
                raise SandboxError(f"Referenced {ref.phase} artifact missing: '{fp}'.")
            actual_sha = sha256_file(fp)
            if actual_sha != ref.sha256:
                raise SandboxError(
                    f"Checksum mismatch for {ref.phase} artifact '{fp}': "
                    f"expected {ref.sha256}, actual {actual_sha}."
                )
            refs.append(ref)

        expected_id = compute_bundle_id(refs[0].sha256, refs[1].sha256, refs[2].sha256)
        if data["bundle_id"] != expected_id:
            raise SandboxError(
                f"Bundle ID mismatch: expected '{expected_id}', found '{data['bundle_id']}'."
            )

        return ArtifactBundleManifest(
            bundle_id=data["bundle_id"],
            evaluation_ref=refs[0],
            investigation_ref=refs[1],
            remediation_plan_ref=refs[2],
            dataset_fingerprint=data["dataset_fingerprint"],
            calibration_fingerprint=data["calibration_fingerprint"],
            checksum_integrity_note=data["checksum_integrity_note"],
            created_at_utc=data["created_at_utc"],
        )

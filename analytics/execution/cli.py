"""Phase 17: Offline inspection and audit CLI for Unified Execution Orchestration.

No real Neon, PostgreSQL, dbt, or external OIDC calls are performed by this CLI.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

from analytics.execution.audit_log import AuditIntegrityError, SignedAuditLog
from analytics.execution.orchestrator import (
    DEFAULT_ORCHESTRATION_ROOT,
    UnifiedExecutionOrchestrator,
)
from analytics.execution.readiness import assert_all_live_flags_disabled
from analytics.execution.run_models import OrchestrationError


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python -m analytics.execution.cli",
        description=(
            "DriftMedic Phase 17 — Unified Execution Orchestration CLI "
            "(offline/mocked inspection & flag verification only)."
        ),
    )
    p.add_argument("--output-root", type=Path, default=DEFAULT_ORCHESTRATION_ROOT)
    sub = p.add_subparsers(dest="command", required=True)

    sub.add_parser("preflight", help="Verify all live execution flags remain disabled.")
    sub.add_parser("list-runs", help="List saved mocked orchestration runs.")

    p_show = sub.add_parser("show-run", help="Display a saved execution_run.json.")
    p_show.add_argument("run", help="run_id or JSON path.")

    p_ver = sub.add_parser("verify-run", help="Verify a saved run reports mocked_only=true and zero mutation.")
    p_ver.add_argument("run", help="run_id or JSON path.")

    p_cmp = sub.add_parser("compare-runs", help="Compare two saved orchestration runs.")
    p_cmp.add_argument("run_1")
    p_cmp.add_argument("run_2")

    p_aud = sub.add_parser("validate-audit", help="Verify hash chain and HMAC signatures for an audit log.")
    p_aud.add_argument("audit_log", type=Path)
    p_aud.add_argument("--key-id", default="local-hmac-v1")
    p_aud.add_argument("--hmac-key-env", default="DRIFTMEDIC_AUDIT_HMAC_KEY")

    return p


def _load_run_file(output_root: Path, run_id_or_path: str) -> dict:
    p = Path(run_id_or_path)
    if not p.is_file():
        p = output_root / run_id_or_path / "execution_run.json"
    if not p.is_file():
        raise OrchestrationError(f"Execution run not found: '{run_id_or_path}'.")
    return json.loads(p.read_text(encoding="utf-8"))


def main(argv: Sequence[str] | None = None) -> int:
    import os

    args = build_parser().parse_args(argv)
    try:
        if args.command == "preflight":
            flags = assert_all_live_flags_disabled()
            print(json.dumps({"preflight_ok": True, "mocked_only": True, "flags": flags}, indent=2))
            return 0

        if args.command == "list-runs":
            items = []
            if args.output_root.is_dir():
                for p in sorted(args.output_root.glob("*/execution_run.json")):
                    try:
                        d = json.loads(p.read_text(encoding="utf-8"))
                    except (json.JSONDecodeError, OSError):
                        continue
                    items.append(
                        {
                            "run_id": d.get("run_id"),
                            "status": d.get("status"),
                            "action_id": d.get("action_id"),
                            "mocked_only": d.get("mocked_only"),
                            "path": str(p.resolve()),
                        }
                    )
            print(json.dumps(items, indent=2))
            return 0

        if args.command == "show-run":
            print(json.dumps(_load_run_file(args.output_root, args.run), indent=2))
            return 0

        if args.command == "verify-run":
            d = _load_run_file(args.output_root, args.run)
            ver = d.get("verification") or {}
            ok = bool(d.get("mocked_only") is True and ver.get("data_modified") is False)
            print(json.dumps({"run_id": d.get("run_id"), "verified": ok, "status": d.get("status")}, indent=2))
            return 0 if ok else 1

        if args.command == "compare-runs":
            r1 = _load_run_file(args.output_root, args.run_1)
            r2 = _load_run_file(args.output_root, args.run_2)
            print(json.dumps(UnifiedExecutionOrchestrator.compare_runs(r1, r2), indent=2))
            return 0

        if args.command == "validate-audit":
            key_str = os.environ.get(args.hmac_key_env, "")
            if not key_str:
                raise OrchestrationError(
                    f"Environment variable '{args.hmac_key_env}' must be set to verify HMAC signatures."
                )
            count = SignedAuditLog(
                args.audit_log, hmac_key=key_str.encode("utf-8"), key_id=args.key_id
            ).verify_all()
            print(json.dumps({"valid": True, "events_verified": count}, indent=2))
            return 0

    except (OrchestrationError, AuditIntegrityError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 1

    return 2


if __name__ == "__main__":
    raise SystemExit(main())

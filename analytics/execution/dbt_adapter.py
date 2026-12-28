"""Stage 16.3: Allowlisted read-only dbt test/compile adapter (mocked offline).

Rejects wildcards, unrestricted selectors, shell execution, and bare `dbt run`.
No real dbt subprocess is launched in Stages 16.1-16.3.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Callable

ALLOWED_DBT_SUBCOMMANDS = frozenset({"test", "compile"})
_UNSAFE_DBT_PROJECT_RE = re.compile(
    r"\b(pre-hook|post-hook|pre_hook|post_hook|on-run-start|on-run-end|store_failures|run_query)\b",
    re.IGNORECASE,
)
ALLOWED_DBT_SELECTORS = frozenset(
    {
        "stg_online_retail_ii",
        "stg_online_retail_ii__source_audit",
        "int_online_retail_ii__invoice_metrics",
        "int_online_retail_ii__dq_baseline",
        "dim_trading_calendar",
        "fct_daily_retail_kpis",
        "assert_dq_group1_completeness_invariants",
        "assert_dq_group2_duplicate_invariants",
        "assert_dq_group3_repeated_pair_invariants",
        "assert_dq_group4_quantity_invariants",
        "assert_dq_group5_price_invariants",
        "assert_dq_group6_date_and_id_invariants",
        "assert_dq_group7_schema_and_invoice_invariants",
        "assert_dq_group8_volume_and_batch_invariants",
        "assert_dq_group9_freshness_deferred_contract",
    }
)
_UNSAFE_SELECTOR_RE = re.compile(r"[\s*+@,;:|&$`()<>]")


class DbtSafetyError(RuntimeError):
    """Raised on unsafe dbt subcommand, selector, or shell flag."""


class DbtReadOnlyAdapter:
    """Builds and invokes allowlisted read-only dbt commands with shell=False."""

    def __init__(self, *, command_runner: Callable[[list[str]], int]) -> None:
        self._command_runner = command_runner

    def build_command(
        self,
        *,
        subcommand: str,
        selectors: list[str],
        target: str = "sandbox",
    ) -> list[str]:
        if subcommand not in ALLOWED_DBT_SUBCOMMANDS:
            raise DbtSafetyError(
                f"Forbidden dbt subcommand '{subcommand}'. "
                f"Only {sorted(ALLOWED_DBT_SUBCOMMANDS)} allowed (bare 'dbt run' is rejected)."
            )
        if target in ("production", "prod", "dev"):
            raise DbtSafetyError(f"Forbidden dbt target '{target}'; only isolated sandbox allowed.")
        if not selectors:
            raise DbtSafetyError("Unrestricted dbt execution rejected: explicit --select list required.")

        validated: list[str] = []
        for sel in selectors:
            if not sel or _UNSAFE_SELECTOR_RE.search(sel):
                raise DbtSafetyError(
                    f"Unsafe dbt selector '{sel}': wildcards, graph operators, and shell chars rejected."
                )
            if sel not in ALLOWED_DBT_SELECTORS:
                raise DbtSafetyError(f"Selector '{sel}' is not in ALLOWED_DBT_SELECTORS.")
            validated.append(sel)

        cmd = ["dbt", subcommand, "--target", target, "--select", *validated]
        if subcommand == "test":
            cmd.append("--no-store-failures")
        return cmd

    @staticmethod
    def inspect_project_read_only(dbt_project_dir: Path) -> dict[str, object]:
        """Static safety check verifying dbt project has no hooks, store_failures, or run_query."""
        root = Path(dbt_project_dir)
        findings: list[str] = []
        scan_paths = [root / "dbt_project.yml"]
        for sub in ("macros", "models", "tests"):
            d = root / sub
            if d.is_dir():
                scan_paths.extend(p for p in d.rglob("*") if p.is_file() and p.suffix in (".sql", ".yml", ".yaml"))
        for p in scan_paths:
            if not p.is_file():
                continue
            text = p.read_text(encoding="utf-8")
            m = _UNSAFE_DBT_PROJECT_RE.search(text)
            if m:
                findings.append(f"{p.name}: found '{m.group(1)}'")
        return {
            "read_only_safe": len(findings) == 0,
            "files_scanned": len([p for p in scan_paths if p.is_file()]),
            "findings": findings,
        }

    def run(
        self,
        *,
        subcommand: str,
        selectors: list[str],
        target: str = "sandbox",
        shell: bool = False,
    ) -> int:
        if shell is not False:
            raise DbtSafetyError("Shell execution (shell=True) is strictly forbidden.")
        cmd = self.build_command(subcommand=subcommand, selectors=selectors, target=target)
        return self._command_runner(cmd)

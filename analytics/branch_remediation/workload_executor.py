"""Production-quality PostgreSQL/dbt workload executor for isolated Neon child branches.

Executes allowlisted dbt commands (`compile`, `run`, `test`) with `shell=False`
inside disposable temporary workspaces against verified, unpooled disposable
Neon child branches only. Never leaks secrets into profiles.yml, logs, or
child-process environment variables.
"""

from __future__ import annotations

import json
import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable
from urllib.parse import unquote, urlparse

from analytics.branch_remediation.models import PatchFileChange
from analytics.branch_remediation.verifier import (
    ALLOWED_DBT_SUBCOMMANDS,
    prepare_isolated_dbt_workspace,
    run_allowlisted_dbt_command,
)
from analytics.execution.neon_client import (
    NeonBranchClient,
    NeonBranchError,
    NeonBranchRecord,
)
from analytics.observability.logging import redact_string

_SAFE_SELECTOR_RE = re.compile(r"^[A-Za-z0-9_.:-]+$")
DEFAULT_DBT_VERIFY_SELECTORS: tuple[str, ...] = (
    "stg_online_retail_ii",
    "stg_online_retail_ii__source_audit",
)
_ZERO_MATCH_RE = re.compile(
    r"(does not match any enabled nodes|Nothing to do\.|Done\. PASS=0 WARN=0 ERROR=0 SKIP=0 TOTAL=0)",
    re.IGNORECASE,
)
_FORBIDDEN_TARGETS = frozenset({"production", "prod", "dev"})
_FORBIDDEN_DATABASES = frozenset({"production", "prod", "postgres"})
_SAFE_OS_ENV_KEYS = (
    "PATH",
    "Path",
    "PATHEXT",
    "SYSTEMROOT",
    "SystemRoot",
    "WINDIR",
    "TEMP",
    "TMP",
    "HOME",
    "USERPROFILE",
    "LANG",
    "LC_ALL",
)


class WorkloadExecutionError(RuntimeError):
    """Raised when workload configuration, branch URI, or selector validation fails."""


@dataclass(frozen=True)
class ParsedPostgresTarget:
    """In-memory connection parameters parsed from an unpooled Neon child branch URI."""

    host: str
    port: int
    database: str
    user: str
    password: str
    sslmode: str = "require"


def _scrub(text: str, active_password: str = "") -> str:
    cleaned = redact_string(text or "")
    if active_password and active_password in cleaned:
        cleaned = cleaned.replace(active_password, "[REDACTED]")
    return cleaned


def _validate_selectors(selectors: tuple[str, ...] | list[str]) -> list[str]:
    if not selectors:
        raise WorkloadExecutionError("At least one explicit dbt selector is required.")
    validated: list[str] = []
    for raw in selectors:
        sel = raw.strip()
        if not sel or not _SAFE_SELECTOR_RE.match(sel):
            raise WorkloadExecutionError(
                f"Unsafe dbt selector '{raw}': wildcards, whitespace, and shell characters are rejected."
            )
        validated.append(sel)
    return validated


def parse_and_validate_branch_uri(
    uri: str,
    *,
    expected_database: str | None = None,
) -> ParsedPostgresTarget:
    """Parse and validate a direct unpooled PostgreSQL URI for a disposable child branch."""
    if not uri or not uri.strip():
        raise WorkloadExecutionError("Empty connection URI returned for disposable branch.")
    parsed = urlparse(uri.strip())
    if parsed.scheme not in ("postgres", "postgresql"):
        raise WorkloadExecutionError(
            f"Unsupported URI scheme '{parsed.scheme}'; expected postgres/postgresql."
        )
    host = (parsed.hostname or "").strip()
    if not host:
        raise WorkloadExecutionError("Connection URI is missing hostname.")
    if "-pooler" in host.lower():
        raise WorkloadExecutionError(
            f"Refusing pooled endpoint '{host}'; direct unpooled endpoint required."
        )
    database = unquote((parsed.path or "").lstrip("/")).strip()
    if not database:
        raise WorkloadExecutionError("Connection URI is missing database name.")
    if database.lower() in _FORBIDDEN_DATABASES:
        raise WorkloadExecutionError(
            f"Refusing forbidden database '{database}' for sandbox verification."
        )
    if expected_database and database != expected_database:
        raise WorkloadExecutionError(
            f"Database mismatch: expected '{expected_database}', got '{database}'."
        )
    user = unquote(parsed.username or "").strip()
    password = unquote(parsed.password or "")
    if not user:
        raise WorkloadExecutionError("Connection URI is missing username.")
    port = int(parsed.port or 5432)
    return ParsedPostgresTarget(
        host=host,
        port=port,
        database=database,
        user=user,
        password=password,
        sslmode="require",
    )


def build_minimal_dbt_env(
    target: ParsedPostgresTarget,
    *,
    dbt_target: str = "sandbox",
    dbt_schema: str = "staging",
    base_env: dict[str, str] | None = None,
) -> dict[str, str]:
    """Build a least-privilege child-process env with zero unrelated secrets."""
    source_env = os.environ if base_env is None else base_env
    env: dict[str, str] = {}
    for key in _SAFE_OS_ENV_KEYS:
        if key in source_env:
            env[key] = source_env[key]
    env.update(
        {
            "DBT_TARGET": dbt_target,
            "DBT_POSTGRES_HOST": target.host,
            "DBT_POSTGRES_PORT": str(target.port),
            "DBT_POSTGRES_DB": target.database,
            "DBT_POSTGRES_USER": target.user,
            "DBT_POSTGRES_PASSWORD": target.password,
            "DBT_POSTGRES_SSLMODE": target.sslmode,
            "DBT_POSTGRES_SCHEMA": dbt_schema,
            "DBT_SEND_ANONYMOUS_USAGE_STATS": "false",
            "DBT_USE_COLORS": "false",
        }
    )
    return env


def write_disposable_profiles_yml(
    profiles_dir: Path,
    *,
    profile_name: str = "driftmedic",
    target_name: str = "sandbox",
    threads: int = 2,
    connect_timeout: int = 15,
) -> Path:
    """Write a credential-free dbt profiles.yml referencing environment variables only."""
    if target_name.lower() in _FORBIDDEN_TARGETS:
        raise WorkloadExecutionError(
            f"Forbidden dbt target '{target_name}'; only isolated sandbox target allowed."
        )
    profiles_dir.mkdir(parents=True, exist_ok=True)
    content = (
        f"{profile_name}:\n"
        f"  target: {target_name}\n"
        f"  outputs:\n"
        f"    {target_name}:\n"
        f"      type: postgres\n"
        f'      host: "{{{{ env_var(\'DBT_POSTGRES_HOST\') }}}}"\n'
        f'      port: "{{{{ env_var(\'DBT_POSTGRES_PORT\', \'5432\') | int }}}}"\n'
        f'      dbname: "{{{{ env_var(\'DBT_POSTGRES_DB\') }}}}"\n'
        f'      user: "{{{{ env_var(\'DBT_POSTGRES_USER\') }}}}"\n'
        f'      password: "{{{{ env_var(\'DBT_POSTGRES_PASSWORD\') }}}}"\n'
        f'      schema: "{{{{ env_var(\'DBT_POSTGRES_SCHEMA\', \'staging\') }}}}"\n'
        f'      sslmode: "{{{{ env_var(\'DBT_POSTGRES_SSLMODE\', \'require\') }}}}"\n'
        f"      threads: {int(threads)}\n"
        f"      connect_timeout: {int(connect_timeout)}\n"
    )
    out = profiles_dir / "profiles.yml"
    out.write_text(content, encoding="utf-8")
    return out


def extract_executed_node_ids_from_run_results(project_dir: Path) -> list[str] | None:
    """Return executed node unique IDs from `target/run_results.json`, or None if absent/unreadable."""
    results_path = project_dir / "target" / "run_results.json"
    if not results_path.is_file():
        return None
    try:
        payload = json.loads(results_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    results = payload.get("results")
    if not isinstance(results, list):
        return None
    return [
        str(entry.get("unique_id", "")).strip()
        for entry in results
        if isinstance(entry, dict) and str(entry.get("unique_id", "")).strip()
    ]


def _missing_explicit_model_selectors(
    selectors: tuple[str, ...],
    executed_ids: list[str],
    subcommand: str,
) -> list[str]:
    """Verify explicit model selectors actually ran during compile/run (not just unrelated nodes)."""
    if subcommand not in ("compile", "run"):
        return []
    explicit_models = [s for s in selectors if ":" not in s]
    if not explicit_models:
        return []
    missing: list[str] = []
    for sel in explicit_models:
        suffix = f".{sel}"
        if not any(uid.endswith(suffix) or uid == sel for uid in executed_ids):
            missing.append(sel)
    return missing


def extract_failed_rules_from_run_results(project_dir: Path) -> list[str]:
    """Extract failing or errored dbt test unique IDs from `target/run_results.json`."""
    results_path = project_dir / "target" / "run_results.json"
    if not results_path.is_file():
        return []
    try:
        payload = json.loads(results_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    failed: list[str] = []
    for entry in payload.get("results", []):
        if not isinstance(entry, dict):
            continue
        status = str(entry.get("status", "")).lower()
        uid = str(entry.get("unique_id", "")).strip()
        if status in ("fail", "error") and uid:
            failed.append(uid)
    return sorted(set(failed))


def default_postgres_probe(target: ParsedPostgresTarget, *, timeout_seconds: float = 10.0) -> dict[str, Any]:
    """Verify live PostgreSQL connectivity and confirm `current_database()` is non-production."""
    try:
        import psycopg  # type: ignore[import-not-found]
    except ImportError as exc:
        raise WorkloadExecutionError(
            "psycopg is required for live PostgreSQL branch verification probes."
        ) from exc

    conn = None
    try:
        conn = psycopg.connect(
            host=target.host,
            port=target.port,
            dbname=target.database,
            user=target.user,
            password=target.password,
            sslmode=target.sslmode,
            connect_timeout=max(1, int(timeout_seconds)),
        )
        with conn.cursor() as cur:
            cur.execute("SET TRANSACTION READ ONLY")
            cur.execute("SELECT current_database(), current_user")
            row = cur.fetchone()
        conn.rollback()
    except Exception as exc:
        raise WorkloadExecutionError(
            f"PostgreSQL connectivity check failed: {_scrub(str(exc), target.password)}"
        ) from None
    finally:
        if conn is not None:
            conn.close()

    if not row:
        raise WorkloadExecutionError("PostgreSQL probe returned no database identity.")
    active_db = str(row[0])
    if active_db.lower() in _FORBIDDEN_DATABASES or active_db != target.database:
        raise WorkloadExecutionError(
            f"PostgreSQL target mismatch: expected '{target.database}', got '{active_db}'."
        )
    return {"database": active_db, "user": str(row[1]), "status": "OK"}


class PostgresDbtWorkloadExecutor:
    """Runs before/after dbt compile/run/test verification on an isolated Neon child branch."""

    def __init__(
        self,
        *,
        repo_root: Path,
        database_name: str,
        role_name: str | None = None,
        dbt_executable: str = "dbt",
        selectors: tuple[str, ...] = DEFAULT_DBT_VERIFY_SELECTORS,
        target_name: str = "sandbox",
        dbt_schema: str = "staging",
        command_timeout_seconds: float = 120.0,
        dbt_runner: Callable[..., dict[str, Any]] = run_allowlisted_dbt_command,
        workspace_preparer: Callable[..., Path] = prepare_isolated_dbt_workspace,
        results_parser: Callable[[Path], list[str]] = extract_failed_rules_from_run_results,
        db_probe: Callable[[ParsedPostgresTarget], dict[str, Any]] | None = None,
    ) -> None:
        if not database_name or database_name.strip().lower() in _FORBIDDEN_DATABASES:
            raise WorkloadExecutionError(
                f"Forbidden or empty verification database_name '{database_name}'."
            )
        if target_name.strip().lower() in _FORBIDDEN_TARGETS:
            raise WorkloadExecutionError(
                f"Forbidden dbt target '{target_name}'; only isolated sandbox target allowed."
            )
        if command_timeout_seconds <= 0:
            raise WorkloadExecutionError("command_timeout_seconds must be positive.")

        self.repo_root = Path(repo_root).resolve()
        self.database_name = database_name.strip()
        self.role_name = role_name.strip() if role_name and role_name.strip() else None
        self.dbt_executable = dbt_executable.strip() or "dbt"
        self.selectors = tuple(_validate_selectors(selectors))
        self.target_name = target_name.strip()
        self.dbt_schema = dbt_schema.strip() or "staging"
        self.command_timeout_seconds = float(command_timeout_seconds)
        self._dbt_runner = dbt_runner
        self._workspace_preparer = workspace_preparer
        self._results_parser = results_parser
        self._db_probe = db_probe

    def _run_phase(
        self,
        *,
        phase_name: str,
        changes: list[PatchFileChange],
        env: dict[str, str],
        active_password: str,
        include_dbt_run: bool,
    ) -> dict[str, Any]:
        commands_run: list[dict[str, Any]] = []
        workspace: Path | None = None
        try:
            workspace = self._workspace_preparer(repo_root=self.repo_root, changes=changes)
            project_dir = workspace / "analytics" / "dbt"
            profiles_dir = workspace / ".dbt_profiles"
            write_disposable_profiles_yml(
                profiles_dir,
                target_name=self.target_name,
            )

            subcommands = ("compile", "run", "test") if include_dbt_run else ("compile", "test")
            for subcmd in subcommands:
                if subcmd not in ALLOWED_DBT_SUBCOMMANDS:
                    raise WorkloadExecutionError(f"Disallowed dbt subcommand '{subcmd}'.")
                res = self._dbt_runner(
                    dbt_executable=self.dbt_executable,
                    subcommand=subcmd,
                    project_dir=project_dir,
                    profiles_dir=profiles_dir,
                    selectors=list(self.selectors),
                    env=env,
                    timeout_seconds=self.command_timeout_seconds,
                )
                sanitized = {
                    "command": list(res.get("command", [subcmd])),
                    "returncode": res.get("returncode"),
                    "status": res.get("status", "ERROR"),
                    "stdout_tail": _scrub(str(res.get("stdout_tail", "")), active_password),
                    "stderr_tail": _scrub(str(res.get("stderr_tail", "")), active_password),
                }
                commands_run.append(sanitized)
                if sanitized["status"] != "SUCCESS" or sanitized["returncode"] != 0:
                    return {
                        "phase": phase_name,
                        "dbt_status": "ERROR",
                        "dq_status": "ERROR",
                        "failed_step": subcmd,
                        "failed_rules": [f"DBT_{subcmd.upper()}_FAILED"],
                        "commands": commands_run,
                    }
                combined_out = f"{sanitized['stdout_tail']}\n{sanitized['stderr_tail']}"
                executed_ids = extract_executed_node_ids_from_run_results(project_dir)
                missing_models = (
                    _missing_explicit_model_selectors(self.selectors, executed_ids, subcmd)
                    if executed_ids is not None
                    else []
                )
                if (executed_ids is not None and len(executed_ids) == 0) or missing_models or _ZERO_MATCH_RE.search(combined_out):
                    detail = (
                        f"dbt '{subcmd}' missed expected model selector(s): {missing_models}."
                        if missing_models
                        else f"dbt '{subcmd}' matched zero nodes for selectors {list(self.selectors)}."
                    )
                    return {
                        "phase": phase_name,
                        "dbt_status": "ERROR",
                        "dq_status": "ERROR",
                        "failed_step": subcmd,
                        "failed_rules": ["DBT_SELECTOR_MATCHED_NO_NODES"],
                        "error": detail,
                        "commands": commands_run,
                    }

            failed_rules = list(self._results_parser(project_dir))
            return {
                "phase": phase_name,
                "dbt_status": "SUCCESS",
                "dq_status": "FAIL" if failed_rules else "PASS",
                "failed_rules": failed_rules,
                "commands": commands_run,
            }
        except Exception as exc:
            return {
                "phase": phase_name,
                "dbt_status": "ERROR",
                "dq_status": "ERROR",
                "failed_rules": [f"{phase_name.upper()}_EXECUTION_ERROR"],
                "error": _scrub(str(exc), active_password),
                "commands": commands_run,
            }
        finally:
            if workspace is not None:
                shutil.rmtree(workspace, ignore_errors=True)

    def execute(
        self,
        *,
        branch: NeonBranchRecord,
        neon_client: NeonBranchClient,
        changes: list[PatchFileChange],
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Execute BEFORE (unpatched) and AFTER (patched) dbt workloads on `branch`."""
        try:
            neon_client.validate_execution_target(branch)
            uri = neon_client.get_branch_connection_uri(
                branch,
                database_name=self.database_name,
                role_name=self.role_name,
            )
            target = parse_and_validate_branch_uri(uri, expected_database=self.database_name)
        except (NeonBranchError, WorkloadExecutionError) as exc:
            err = _scrub(str(exc))
            error_state = {
                "phase": "connect",
                "dbt_status": "ERROR",
                "dq_status": "ERROR",
                "failed_rules": ["BRANCH_CONNECTION_ERROR"],
                "error": err,
                "commands": [],
            }
            return error_state, dict(error_state)

        if self._db_probe is not None:
            try:
                probe_info = self._db_probe(target)
            except Exception as exc:
                err = _scrub(str(exc), target.password)
                error_state = {
                    "phase": "probe",
                    "dbt_status": "ERROR",
                    "dq_status": "ERROR",
                    "failed_rules": ["POSTGRES_PROBE_ERROR"],
                    "error": err,
                    "commands": [],
                }
                return error_state, dict(error_state)
        else:
            probe_info = {"database": target.database, "status": "SKIPPED"}

        env = build_minimal_dbt_env(
            target,
            dbt_target=self.target_name,
            dbt_schema=self.dbt_schema,
        )

        before_state = self._run_phase(
            phase_name="before",
            changes=[],
            env=env,
            active_password=target.password,
            include_dbt_run=False,
        )
        before_state["probe"] = probe_info

        if before_state.get("dbt_status") == "ERROR":
            after_state = {
                "phase": "after",
                "dbt_status": "ERROR",
                "dq_status": "ERROR",
                "failed_rules": ["SKIPPED_DUE_TO_BEFORE_FAILURE"],
                "commands": [],
                "probe": probe_info,
            }
            return before_state, after_state

        after_state = self._run_phase(
            phase_name="after",
            changes=changes,
            env=env,
            active_password=target.password,
            include_dbt_run=True,
        )
        after_state["probe"] = probe_info
        return before_state, after_state

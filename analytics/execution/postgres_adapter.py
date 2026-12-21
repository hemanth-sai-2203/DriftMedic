"""Stage 16.3: Read-only PostgreSQL adapter with endpoint verification & redaction.

Tested strictly with mocked connection factories in Stages 16.1-16.3.
Enforces read-only transactions, statement_timeout, least-privilege target checks,
and secret redaction. Blocks all DML/DDL statements.
"""

from __future__ import annotations

import re
from typing import Any, Callable

from analytics.execution.neon_client import NeonBranchRecord, NeonBranchClient

_FORBIDDEN_SQL_RE = re.compile(
    r"\b(INSERT|UPDATE|DELETE|MERGE|DROP|ALTER|TRUNCATE|CREATE|GRANT|REVOKE|COPY|VACUUM|"
    r"pg_sleep|pg_terminate_backend|pg_cancel_backend|dblink|lo_import|lo_export|"
    r"set_config|pg_read_file|pg_read_binary_file|pg_write_file|pg_execute_server_program)\b",
    re.IGNORECASE,
)
_SECRET_RE = re.compile(
    r"(postgres(?:ql)?://[^:\s]+:)([^@\s]+)(@)"
    r"|(password\s*=\s*)([^\s;]+)"
    r"|(NEON_API_KEY\s*=\s*)([^\s]+)",
    re.IGNORECASE,
)


class PostgresSafetyError(RuntimeError):
    """Raised on forbidden SQL, endpoint mismatch, or unsafe DB configuration."""


def redact_secrets(text: str) -> str:
    """Redact Postgres URI passwords, key=value passwords, and API keys from logs."""
    return _SECRET_RE.sub(
        lambda m: (
            f"{m.group(1)}***REDACTED***{m.group(3)}"
            if m.group(1)
            else f"{m.group(4) or m.group(6)}***REDACTED***"
        ),
        text,
    )


def assert_sql_read_only(sql: str) -> None:
    """Reject empty SQL, multi-statement injection, and any DML/DDL keyword."""
    stripped = (sql or "").strip()
    if not stripped:
        raise PostgresSafetyError("SQL query must be non-empty.")
    # Allow a single trailing semicolon only
    body = stripped[:-1].strip() if stripped.endswith(";") else stripped
    if ";" in body:
        raise PostgresSafetyError("Multi-statement SQL is forbidden in read-only sandbox adapter.")
    match = _FORBIDDEN_SQL_RE.search(body)
    if match:
        raise PostgresSafetyError(
            f"Forbidden non-read-only SQL keyword '{match.group(1).upper()}' rejected."
        )
    if not re.match(r"^(SELECT|WITH|EXPLAIN)\b", body, re.IGNORECASE):
        raise PostgresSafetyError("Only SELECT, WITH, or EXPLAIN read-only statements are allowed.")


class ReadOnlyPostgresAdapter:
    """Read-only PostgreSQL query adapter backed by an injected connection factory."""

    def __init__(
        self,
        *,
        branch: NeonBranchRecord,
        branch_client: NeonBranchClient,
        expected_database: str,
        expected_role: str,
        connection_factory: Callable[[str], Any],
        statement_timeout_ms: int = 15_000,
        lock_timeout_ms: int = 5_000,
        connect_timeout_s: int = 15,
        sslmode: str = "verify-full",
        protected_endpoints: frozenset[str] = frozenset(),
    ) -> None:
        branch_client.validate_execution_target(branch)
        if not branch.endpoint_host:
            raise PostgresSafetyError("Disposable branch lacks verified endpoint_host.")
        if branch.endpoint_host in protected_endpoints:
            raise PostgresSafetyError("Refusing protected endpoint_host for sandbox connection.")
        if "-pooler" in branch.endpoint_host.lower():
            raise PostgresSafetyError("Refusing pooled endpoint; direct unpooled host required.")
        if sslmode != "verify-full":
            raise PostgresSafetyError(
                f"Unsafe TLS sslmode '{sslmode}'; 'verify-full' required for certificate + host verification."
            )
        if expected_role in ("neondb_owner", "postgres", "admin"):
            raise PostgresSafetyError(
                f"Refusing privileged role '{expected_role}'; use least-privilege read-only role."
            )
        self.branch = branch
        self.expected_database = expected_database
        self.expected_role = expected_role
        self._connection_factory = connection_factory
        self.statement_timeout_ms = statement_timeout_ms
        self.lock_timeout_ms = lock_timeout_ms
        self.connect_timeout_s = connect_timeout_s
        self.sslmode = sslmode

    def execute_readonly(self, sql: str, params: tuple[Any, ...] | None = None) -> list[tuple[Any, ...]]:
        """Verify target DB/endpoint/role, enforce READ ONLY tx + timeouts, and run query.

        NOTE: Keyword/function blocking is defense-in-depth only. Production callers
        should invoke fixed, reviewed SQL templates from query_catalogue.py.
        """
        assert_sql_read_only(sql)
        conn = self._connection_factory(self.branch.endpoint_host or "")
        try:
            with conn.cursor() as cur:
                cur.execute(f"SET LOCAL statement_timeout = {int(self.statement_timeout_ms)}")
                cur.execute(f"SET LOCAL lock_timeout = {int(self.lock_timeout_ms)}")
                cur.execute("SET TRANSACTION READ ONLY")
                cur.execute("SELECT current_database(), current_user")
                row = cur.fetchone()
                if not row:
                    raise PostgresSafetyError("Failed to verify active database and role.")
                active_db, active_role = row[0], row[1]
                if active_db != self.expected_database:
                    raise PostgresSafetyError(
                        f"Database mismatch: expected '{self.expected_database}', got '{active_db}'."
                    )
                if active_role != self.expected_role:
                    raise PostgresSafetyError(
                        f"Role mismatch: expected '{self.expected_role}', got '{active_role}'."
                    )
                # Privilege verification (returns (rolsuper, rolcreatedb, rolcreaterole) when provided)
                cur.execute(
                    "SELECT rolsuper, rolcreatedb, rolcreaterole FROM pg_roles WHERE rolname = current_user"
                )
                priv_row = cur.fetchone()
                if priv_row and len(priv_row) == 3 and any(bool(flag) for flag in priv_row):
                    raise PostgresSafetyError(
                        f"Database privilege check failed: role '{active_role}' holds elevated flags."
                    )
                cur.execute(sql, params) if params is not None else cur.execute(sql)
                rows = cur.fetchall()
            conn.rollback()  # Always roll back even on read-only queries
            return list(rows)
        except PostgresSafetyError:
            conn.rollback()
            raise
        except Exception as exc:
            conn.rollback()
            raise PostgresSafetyError(redact_secrets(str(exc))) from None
        finally:
            conn.close()

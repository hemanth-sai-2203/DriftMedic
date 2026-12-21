"""Stage 16.3 tests: Mocked read-only PostgreSQL and allowlisted dbt adapters."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from analytics.execution.dbt_adapter import DbtReadOnlyAdapter, DbtSafetyError
from analytics.execution.neon_client import NeonBranchClient, NeonBranchRecord
from analytics.execution.postgres_adapter import (
    PostgresSafetyError,
    ReadOnlyPostgresAdapter,
    assert_sql_read_only,
    redact_secrets,
)
from analytics.fault_injection.isolation import (
    EXPECTED_NEON_PROJECT_ID,
    PROTECTED_DEV_BRANCH_ID,
)


class _DummyCursor:
    def __init__(self, db: str, role: str) -> None:
        self.db = db
        self.role = role
        self.executed: list[str] = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, sql: str, params=None) -> None:
        self.executed.append(sql)

    def fetchone(self):
        return (self.db, self.role)

    def fetchall(self):
        return [(42,)]


class _DummyConn:
    def __init__(self, db: str = "driftmedic_dev", role: str = "sandbox_ro") -> None:
        self.cur = _DummyCursor(db, role)
        self.rolled_back = False
        self.closed = False

    def cursor(self):
        return self.cur

    def rollback(self):
        self.rolled_back = True

    def close(self):
        self.closed = True


class _NoopTransport:
    def request(self, method: str, path: str, *, json_body: dict[str, Any] | None = None) -> dict[str, Any]:
        return {}


def _sandbox_branch() -> NeonBranchRecord:
    return NeonBranchRecord(
        project_id=EXPECTED_NEON_PROJECT_ID,
        branch_id="br-sbx-123",
        name="sbx_r1",
        parent_branch_id=PROTECTED_DEV_BRANCH_ID,
        is_default=False,
        endpoint_host="ep-sbx-123.example.internal",
        run_id="r1",
    )


def test_readonly_postgres_adapter_and_sql_guards() -> None:
    for bad_sql in (
        "DELETE FROM raw.online_retail_ii",
        "UPDATE staging.stg_online_retail_ii SET price = 0",
        "DROP TABLE marts.fct_daily_retail_kpis",
        "SELECT 1; DROP TABLE ops.ingestion_batches",
    ):
        with pytest.raises(PostgresSafetyError):
            assert_sql_read_only(bad_sql)

    client = NeonBranchClient(transport=_NoopTransport())
    br = _sandbox_branch()
    conn = _DummyConn()
    adapter = ReadOnlyPostgresAdapter(
        branch=br,
        branch_client=client,
        expected_database="driftmedic_dev",
        expected_role="sandbox_ro",
        connection_factory=lambda _host: conn,
    )
    rows = adapter.execute_readonly("SELECT COUNT(*) FROM marts.fct_daily_retail_kpis")
    assert rows == [(42,)]
    assert conn.rolled_back is True and conn.closed is True
    assert any("SET TRANSACTION READ ONLY" in s for s in conn.cur.executed)
    assert any("statement_timeout" in s for s in conn.cur.executed)

    # Privileged role refused
    with pytest.raises(PostgresSafetyError, match="privileged role"):
        ReadOnlyPostgresAdapter(
            branch=br,
            branch_client=client,
            expected_database="driftmedic_dev",
            expected_role="neondb_owner",
            connection_factory=lambda _host: _DummyConn(),
        )


def test_secret_redaction() -> None:
    raw = "Error connecting to postgresql://user:supersecret@host/db password=abc NEON_API_KEY=xyz"
    clean = redact_secrets(raw)
    assert "supersecret" not in clean
    assert "abc" not in clean
    assert "xyz" not in clean
    assert "***REDACTED***" in clean


def test_dbt_adapter_allowlist_and_safety() -> None:
    ran: list[list[str]] = []
    adapter = DbtReadOnlyAdapter(command_runner=lambda cmd: (ran.append(cmd) or 0))
    rc = adapter.run(subcommand="test", selectors=["assert_dq_group5_price_invariants"])
    assert rc == 0
    assert ran == [["dbt", "test", "--target", "sandbox", "--select", "assert_dq_group5_price_invariants", "--no-store-failures"]]

    for kwargs in (
        {"subcommand": "run", "selectors": ["stg_online_retail_ii"]},
        {"subcommand": "test", "selectors": []},
        {"subcommand": "test", "selectors": ["*"]},
        {"subcommand": "test", "selectors": ["+fct_daily_retail_kpis"]},
        {"subcommand": "test", "selectors": ["stg_online_retail_ii"], "target": "production"},
        {"subcommand": "test", "selectors": ["stg_online_retail_ii"], "shell": True},
    ):
        with pytest.raises(DbtSafetyError):
            adapter.run(**kwargs)

    scan = DbtReadOnlyAdapter.inspect_project_read_only(REPO_ROOT / "analytics" / "dbt")
    assert scan["read_only_safe"] is True
    assert scan["findings"] == []


def test_postgres_adapter_hardened_checks() -> None:
    client = NeonBranchClient(transport=_NoopTransport())
    pooled_br = NeonBranchRecord(
        project_id=EXPECTED_NEON_PROJECT_ID,
        branch_id="br-sbx-pool",
        name="sbx_pool",
        parent_branch_id=PROTECTED_DEV_BRANCH_ID,
        is_default=False,
        endpoint_host="ep-sbx-pooler.example.internal",
        run_id="pool",
    )
    with pytest.raises(Exception, match="pooled endpoint"):
        ReadOnlyPostgresAdapter(
            branch=pooled_br,
            branch_client=client,
            expected_database="driftmedic_dev",
            expected_role="sandbox_ro",
            connection_factory=lambda _h: _DummyConn(),
        )

    br = _sandbox_branch()
    with pytest.raises(PostgresSafetyError, match="verify-full"):
        ReadOnlyPostgresAdapter(
            branch=br,
            branch_client=client,
            expected_database="driftmedic_dev",
            expected_role="sandbox_ro",
            sslmode="require",
            connection_factory=lambda _h: _DummyConn(),
        )

    with pytest.raises(PostgresSafetyError, match="PG_SLEEP"):
        assert_sql_read_only("SELECT pg_sleep(10)")

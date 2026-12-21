"""Checkpoint persistence for LangGraph investigation workflows.

Supports:
- PostgreSQL-backed `PostgresSaver` via `LANGGRAPH_CHECKPOINT_DATABASE_URL`
  (never connected automatically during offline tests).
- In-memory `MemorySaver` for unit tests and local offline runs.
"""

from __future__ import annotations

from contextlib import contextmanager
from typing import Any, Iterator

from langgraph.checkpoint.memory import MemorySaver


class CheckpointConfigError(RuntimeError):
    """Raised when PostgreSQL checkpoint configuration is invalid."""


def create_postgres_checkpointer_context(database_url: str):
    """Return a context manager yielding a `PostgresSaver` connected to PostgreSQL.

    Note: Caller is responsible for invoking `.setup()` on first run against a
    real PostgreSQL database. Never call with unverified or production URLs.
    """
    if not database_url or not database_url.strip():
        raise CheckpointConfigError(
            "LANGGRAPH_CHECKPOINT_DATABASE_URL is required for PostgreSQL checkpoints."
        )
    if not database_url.startswith(("postgresql://", "postgres://")):
        raise CheckpointConfigError(
            "LANGGRAPH_CHECKPOINT_DATABASE_URL must be a postgresql:// or postgres:// URI."
        )
    from langgraph.checkpoint.postgres import PostgresSaver

    return PostgresSaver.from_conn_string(database_url)


@contextmanager
def open_checkpointer(
    *,
    database_url: str = "",
    prefer_postgres: bool = False,
) -> Iterator[tuple[Any, str]]:
    """Yield `(checkpointer, backend_name)`.

    Uses `PostgresSaver` only when `prefer_postgres=True` and `database_url` is set.
    Otherwise uses `MemorySaver` so offline workflows and tests never touch the network.
    """
    if prefer_postgres and database_url:
        with create_postgres_checkpointer_context(database_url) as saver:
            saver.setup()
            yield saver, "postgres"
        return

    yield MemorySaver(), "memory"


def build_thread_config(thread_id: str) -> dict[str, Any]:
    return {"configurable": {"thread_id": thread_id}}

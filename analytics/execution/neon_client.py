"""Stage 16.2: Neon disposable child-branch lifecycle client and policy guards.

Uses an injected HTTP transport protocol so Stages 16.1-16.3 run strictly offline
with mocked responses. Live Neon API requests remain disabled (Stage 16.4 is NOT
approved). `dev` may ONLY be used as the parent of a disposable child branch.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Protocol

import httpx

from analytics.fault_injection.isolation import (
    EXPECTED_NEON_PROJECT_ID,
    PROTECTED_DEV_BRANCH_ID,
    PROTECTED_PRODUCTION_BRANCH_ID,
)
from analytics.observability.logging import redact_string

DISPOSABLE_BRANCH_PREFIX = "sbx_"
PROTECTED_BRANCH_IDS = frozenset({PROTECTED_PRODUCTION_BRANCH_ID, PROTECTED_DEV_BRANCH_ID})
PROTECTED_BRANCH_NAMES = frozenset({"production", "dev"})
NEON_API_BASE_URL = "https://console.neon.tech/api/v2"


class NeonBranchError(RuntimeError):
    """Raised on forbidden branch target, metadata mismatch, or unsafe cleanup."""


@dataclass(frozen=True)
class NeonBranchRecord:
    project_id: str
    branch_id: str
    name: str
    parent_branch_id: str | None
    is_default: bool
    endpoint_host: str | None = None
    run_id: str | None = None
    expires_at_utc: str | None = None


class NeonHTTPTransport(Protocol):
    """Injected HTTP transport (mocked in tests; real transport in private staging)."""

    def request(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        ...


class NeonHttpxTransport:
    """Real Neon REST API v2 transport using Bearer API key (never logs secrets)."""

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str = NEON_API_BASE_URL,
        timeout_seconds: float = 20.0,
        client: httpx.Client | None = None,
    ) -> None:
        if not api_key or not api_key.strip():
            raise NeonBranchError("Neon API key must be non-empty.")
        if not base_url.startswith("https://"):
            raise NeonBranchError("Neon API base URL must use https://.")
        self._api_key = api_key.strip()
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout_seconds
        self._client = client

    def request(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if not path.startswith("/"):
            raise NeonBranchError(f"Neon API path must start with '/': '{path}'.")
        url = f"{self._base_url}{path}"
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        }
        try:
            if self._client is not None:
                resp = self._client.request(
                    method.upper(), url, json=json_body, headers=headers, timeout=self._timeout
                )
            else:
                with httpx.Client(timeout=self._timeout) as client:
                    resp = client.request(
                        method.upper(), url, json=json_body, headers=headers
                    )
        except Exception as exc:
            raise NeonBranchError(
                f"Neon API transport error on {method.upper()} {path}: {redact_string(str(exc))}"
            ) from None
        if resp.status_code >= 400:
            raise NeonBranchError(
                f"Neon API error HTTP {resp.status_code} on {method.upper()} {path}: "
                f"{redact_string(resp.text[:300])}"
            )
        if not resp.content:
            return {}
        try:
            data = resp.json()
        except ValueError:
            raise NeonBranchError(
                f"Neon API returned non-JSON body on {method.upper()} {path}."
            ) from None
        return data if isinstance(data, dict) else {"data": data}


class NeonBranchClient:
    """Fail-closed disposable child-branch lifecycle manager."""

    def __init__(
        self,
        *,
        project_id: str = EXPECTED_NEON_PROJECT_ID,
        approved_parent_branch_id: str = PROTECTED_DEV_BRANCH_ID,
        transport: NeonHTTPTransport,
        branch_ttl_hours: int = 2,
    ) -> None:
        if project_id != EXPECTED_NEON_PROJECT_ID:
            raise NeonBranchError(
                f"Unexpected Neon project_id '{project_id}'; expected '{EXPECTED_NEON_PROJECT_ID}'."
            )
        if approved_parent_branch_id == PROTECTED_PRODUCTION_BRANCH_ID:
            raise NeonBranchError("production branch may never be used as a sandbox parent.")
        if approved_parent_branch_id != PROTECTED_DEV_BRANCH_ID:
            raise NeonBranchError(
                f"Unapproved parent branch '{approved_parent_branch_id}'; "
                f"only '{PROTECTED_DEV_BRANCH_ID}' (dev) is permitted."
            )
        if not (1 <= branch_ttl_hours <= 24):
            raise NeonBranchError("branch_ttl_hours must be between 1 and 24.")
        self.project_id = project_id
        self.approved_parent_branch_id = approved_parent_branch_id
        self._transport = transport
        self.branch_ttl_hours = branch_ttl_hours
        self.seen_run_ids: set[str] = set()
        self.audit_events: list[dict[str, Any]] = []

    def validate_execution_target(self, branch: NeonBranchRecord) -> None:
        """Fail closed if a branch is not a valid disposable child of `dev`."""
        if branch.project_id != self.project_id:
            raise NeonBranchError(
                f"Branch project_id mismatch: expected '{self.project_id}', got '{branch.project_id}'."
            )
        if branch.is_default:
            raise NeonBranchError(
                f"Refusing default branch '{branch.branch_id}' as sandbox execution target."
            )
        if branch.branch_id in PROTECTED_BRANCH_IDS or branch.name in PROTECTED_BRANCH_NAMES:
            raise NeonBranchError(
                f"Refusing protected branch '{branch.name}' ({branch.branch_id}) as execution target."
            )
        if branch.parent_branch_id != self.approved_parent_branch_id:
            raise NeonBranchError(
                f"Branch '{branch.branch_id}' has parent '{branch.parent_branch_id}'; "
                f"expected approved dev parent '{self.approved_parent_branch_id}'."
            )
        if not branch.name.startswith(DISPOSABLE_BRANCH_PREFIX):
            raise NeonBranchError(
                f"Branch name '{branch.name}' lacks required prefix '{DISPOSABLE_BRANCH_PREFIX}'."
            )
        if branch.endpoint_host and "-pooler" in branch.endpoint_host.lower():
            raise NeonBranchError(
                f"Refusing pooled endpoint '{branch.endpoint_host}'; direct unpooled endpoint required."
            )

    def create_disposable_branch(
        self,
        *,
        run_id: str,
        now_utc: datetime | None = None,
    ) -> NeonBranchRecord:
        if not run_id or any(c in run_id for c in ("/", "\\", "..", " ")):
            raise NeonBranchError(f"Unsafe run_id for branch creation: '{run_id}'.")
        if run_id in self.seen_run_ids:
            raise NeonBranchError(
                f"Duplicate branch provisioning blocked: run_id '{run_id}' already seen."
            )

        branch_name = f"{DISPOSABLE_BRANCH_PREFIX}{run_id}"
        expires_at = (
            (now_utc or datetime.now(timezone.utc)) + timedelta(hours=self.branch_ttl_hours)
        ).replace(microsecond=0).isoformat()

        resp = self._transport.request(
            "POST",
            f"/projects/{self.project_id}/branches",
            json_body={
                "branch": {
                    "name": branch_name,
                    "parent_id": self.approved_parent_branch_id,
                    "expires_at": expires_at,
                }
            },
        )
        b = resp.get("branch", {})
        record = NeonBranchRecord(
            project_id=str(b.get("project_id", self.project_id)),
            branch_id=str(b.get("id", "")),
            name=str(b.get("name", "")),
            parent_branch_id=b.get("parent_id"),
            is_default=bool(b.get("default", False)),
            endpoint_host=b.get("endpoint_host"),
            run_id=run_id,
            expires_at_utc=expires_at,
        )
        self.validate_execution_target(record)
        self.seen_run_ids.add(run_id)
        self.audit_events.append(
            {
                "event": "BRANCH_CREATED",
                "project_id": record.project_id,
                "branch_id": record.branch_id,
                "parent_branch_id": record.parent_branch_id,
                "run_id": run_id,
                "expires_at_utc": expires_at,
            }
        )
        return record

    def delete_disposable_branch(
        self,
        branch: NeonBranchRecord,
        *,
        expected_run_id: str,
    ) -> bool:
        """Delete ONLY a verified, non-protected disposable branch matching run_id.

        Never deletes an uncertain, unverified, or mismatched branch.
        """
        self.validate_execution_target(branch)
        expected_name = f"{DISPOSABLE_BRANCH_PREFIX}{expected_run_id}"
        if branch.run_id != expected_run_id or branch.name != expected_name:
            raise NeonBranchError(
                f"Refusing deletion of uncertain branch '{branch.name}' ({branch.branch_id}): "
                f"run_id/name mismatch for '{expected_run_id}'."
            )
        self._transport.request(
            "DELETE",
            f"/projects/{self.project_id}/branches/{branch.branch_id}",
        )
        self.audit_events.append(
            {
                "event": "BRANCH_DELETED",
                "project_id": branch.project_id,
                "branch_id": branch.branch_id,
                "run_id": expected_run_id,
            }
        )
        return True

    def get_branch_connection_uri(
        self,
        branch: NeonBranchRecord,
        *,
        database_name: str,
        role_name: str | None = None,
    ) -> str:
        """Fetch an unpooled connection URI securely in memory (never log this return value)."""
        self.validate_execution_target(branch)
        if not database_name or not database_name.strip():
            raise NeonBranchError("database_name is required for connection URI lookup.")
        query = f"?branch_id={branch.branch_id}&database_name={database_name}&pooled=false"
        if role_name and role_name.strip():
            query += f"&role_name={role_name.strip()}"
        resp = self._transport.request(
            "GET",
            f"/projects/{self.project_id}/connection_uri{query}",
        )
        uri = str(resp.get("uri", "")).strip()
        if not uri:
            raise NeonBranchError("Neon connection_uri response omitted 'uri'.")
        if "-pooler" in uri.lower():
            raise NeonBranchError("Neon returned a pooled connection URI; direct unpooled endpoint required.")
        return uri

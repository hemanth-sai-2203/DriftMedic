"""Optional, fail-safe Langfuse LLM & agent observability bridge.

Never crashes core workflows if Langfuse is disabled, unconfigured, or failing.
Redacts sensitive attributes before forwarding to any injected client.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any, Protocol

from analytics.observability.logging import redact_sensitive


@dataclass(frozen=True)
class LangfuseConfig:
    enabled: bool = field(
        default_factory=lambda: os.environ.get("LANGFUSE_ENABLED", "false").lower() == "true"
    )
    public_key: str = field(default_factory=lambda: os.environ.get("LANGFUSE_PUBLIC_KEY", ""))
    secret_key: str = field(default_factory=lambda: os.environ.get("LANGFUSE_SECRET_KEY", ""))
    host: str = field(
        default_factory=lambda: os.environ.get("LANGFUSE_HOST", "https://cloud.langfuse.com")
    )

    def is_configured(self) -> bool:
        return self.enabled and bool(self.public_key.strip()) and bool(self.secret_key.strip())


class LangfuseClientProtocol(Protocol):
    def trace(self, *, name: str, metadata: dict[str, Any]) -> Any: ...
    def log_generation(
        self,
        *,
        trace_id: str,
        name: str,
        model: str,
        latency_ms: float,
        metadata: dict[str, Any],
    ) -> None: ...


class LangfuseBridge:
    """Safe wrapper isolating optional Langfuse telemetry from core workflows."""

    def __init__(
        self,
        config: LangfuseConfig | None = None,
        client: LangfuseClientProtocol | None = None,
    ) -> None:
        self.config = config or LangfuseConfig()
        self._client = client
        self.telemetry_errors: list[str] = []

    @property
    def active(self) -> bool:
        return self._client is not None and (self.config.enabled or self._client is not None)

    def start_trace(self, *, name: str, correlation_id: str, metadata: dict[str, Any]) -> str | None:
        if not self.config.enabled or self._client is None:
            return None
        try:
            safe_meta = redact_sensitive({**metadata, "correlation_id": correlation_id})
            return str(self._client.trace(name=name, metadata=safe_meta))
        except Exception as exc:
            self.telemetry_errors.append(f"start_trace failed: {exc}")
            return None

    def record_generation(
        self,
        *,
        trace_id: str | None,
        name: str,
        model: str,
        latency_ms: float,
        metadata: dict[str, Any],
    ) -> None:
        if not self.config.enabled or self._client is None or not trace_id:
            return
        try:
            self._client.log_generation(
                trace_id=trace_id,
                name=name,
                model=model,
                latency_ms=latency_ms,
                metadata=redact_sensitive(metadata),
            )
        except Exception as exc:
            self.telemetry_errors.append(f"record_generation failed: {exc}")

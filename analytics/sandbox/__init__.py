"""DriftMedic Phase 15 — Offline Fixture Sandbox Execution Readiness.

Implements a pluggable SandboxAdapter interface with Option A (Offline Fixture
Sandbox) only for non-mutating read-only audit verification of M1-M5 actions.
No Neon adapter, local DB backend, network, SQL, or dbt execution is enabled.
"""

from analytics.sandbox.adapter import SandboxAdapter
from analytics.sandbox.adapters.offline_fixture import OfflineFixtureSandboxAdapter
from analytics.sandbox.artifacts import ArtifactBundleManager
from analytics.sandbox.models import (
    SANDBOX_ENGINE_VERSION,
    SANDBOX_LIVE_EXECUTION_ENABLED,
    ArtifactBundleManifest,
    SandboxError,
    SandboxPolicyConfig,
    SandboxRunResult,
    SandboxStatus,
    ValidationDelta,
)
from analytics.sandbox.policy import SandboxPolicyEnforcer
from analytics.sandbox.runner import OfflineSandboxRunner

__all__ = [
    "ArtifactBundleManager",
    "ArtifactBundleManifest",
    "OfflineFixtureSandboxAdapter",
    "OfflineSandboxRunner",
    "SANDBOX_ENGINE_VERSION",
    "SANDBOX_LIVE_EXECUTION_ENABLED",
    "SandboxAdapter",
    "SandboxError",
    "SandboxPolicyConfig",
    "SandboxPolicyEnforcer",
    "SandboxRunResult",
    "SandboxStatus",
    "ValidationDelta",
]

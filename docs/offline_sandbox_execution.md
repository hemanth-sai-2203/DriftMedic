# DriftMedic — Phase 15: Offline Fixture Sandbox Execution Readiness

## 1. Scope & Guarantees

Phase 15 implements **Option A (Offline Fixture Sandbox)** with a pluggable `SandboxAdapter` interface for **non-mutating read-only audit verification** only.

- `ACTION_EXECUTION_ENABLED = False` (Phase 14 preserved).
- `SANDBOX_LIVE_EXECUTION_ENABLED = False` (Phase 15).
- No Neon adapter, local DB backend, network access, SQL, or dbt execution is implemented.
- Phase 12 `backtest` remains stdout-only.
- Production execution readiness is **not** claimed.

## 2. Package Layout (`analytics/sandbox/`)

| Module | Purpose |
|---|---|
| `models.py` | `SandboxStatus`, `SandboxError`, `ArtifactBundleManifest`, `SandboxPolicyConfig`, `ValidationDelta`, `SandboxRunResult`, hard-disabled flag constants. |
| `artifacts.py` | `ArtifactBundleManager` linking Phase 12 → 13 → 14 JSON reports with cross-phase ID/fingerprint checks and SHA-256 checksums. |
| `policy.py` | `SandboxPolicyEnforcer` enforcing `READY_FOR_EXECUTION`, dry-run pass, role checks, plan TTL, and distinct `submitter_id` / `approver_id` / `executor_id`. |
| `adapter.py` | Runtime-checkable `SandboxAdapter` protocol (extensible in Phase 16+). |
| `adapters/offline_fixture.py` | Option A read-only adapter reusing Phase 10 `PROTECTED_PATHS` and `compute_baseline_fingerprint()`. Supports `M1`/`M2`/`M4`/`M5` read-only audits and `M3` read-only `Decimal` price-scale auditing (zero correction). |
| `runner.py` | `OfflineSandboxRunner` orchestrating bundle verify → policy/SoD gate → disposable workspace → pre-snapshot → audit → post-validation → deterministic `sandbox_result.json`. |
| `cli.py` | Subcommands: `create-bundle`, `verify-bundle`, `check-readiness`, `run-offline`, `list`, `show`. |

## 3. Explicit Limitations & Security Disclaimers

1. **Checksum vs. Tamper Protection:** SHA-256 checksums in `ArtifactBundleManifest` verify file consistency and detect accidental modification or stale upstream inputs. They do **not** provide authenticated tamper protection (no HMAC key, PKI signature, or immutable remote store).
2. **Self-Reported Identity:** Local CLI identities (`submitter_id`, `approver_id`, `executor_id`, roles) are self-reported strings for offline workflow testing and are **not** real authentication. External authentication and RBAC are deferred to future backend phases.
3. **Read-Only M3 Audit Only:** `ACT_M3_AUDIT_PRICE_SCALE_AND_PRECISION` runs a read-only `Decimal` `NUMERIC(14,3)` precision check. No price correction or data-changing remediation is implemented.
4. **Deferred Backends:** Neon disposable child-branch and local database sandbox adapters are deferred to Phase 16+.

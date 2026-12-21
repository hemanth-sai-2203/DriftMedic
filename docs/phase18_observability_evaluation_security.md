# DriftMedic — Official Phase 18: Observability, Evaluation and Security

## 1. Observability (`analytics/observability/`)
- **Structured Logging (`logging.py`)**: JSON formatter with `correlation_id` validation/propagation (`contextvars`), `trace_id`, entity IDs, latency, and recursive secret redaction (`api_key`, `password`, `token`, `secret`, `authorization`, PostgreSQL URI credentials, Bearer tokens).
- **Metrics (`metrics.py`)**: Low-cardinality Prometheus registry exposed via `GET /metrics` covering API requests/duration, incidents, RCA executions, investigations, tool calls, Gemini failures, remediation verdicts/approvals, and safety blocks.
- **Langfuse Bridge (`langfuse_bridge.py`)**: Optional, fail-safe wrapper (`LANGFUSE_ENABLED=false` by default). Telemetry errors never fail core workflows, and sensitive attributes are redacted before forwarding.

## 2. Security (`analytics/security/` + existing `analytics/execution/`)
- **OIDC Authentication**: Reuses `analytics/execution/auth.py` (`OIDCVerifier` — RS256-only, JWKS key lookup, `iss`/`aud`/`exp`/`nbf`/`sub` checks, clock skew, `issuer|subject` binding) and `authorize_sod`.
- **RBAC (`rbac.py`)**: Least-privilege roles (`viewer`, `analyst`, `engineer`, `approver`, `admin`) mapped to explicit `Permission` enums and `MCP_TOOL_PERMISSIONS`.
- **Signed Audit Log**: Reuses `analytics/execution/audit_log.py` (`SignedAuditLog` — monotonic `seq`, SHA-256 chain, HMAC-SHA256 signatures, keyring rotation, `verify_all()`).

## 3. Threat Model Summary
| Threat | Mitigation |
|---|---|
| Credential / secret leakage in logs | Recursive key + URI/Bearer regex redaction in `JSONLogFormatter` |
| Token spoofing / algorithm confusion | RS256 allowlist, JWKS `kid` match, exact `iss`/`aud`/`exp`/`nbf` checks |
| Privilege escalation / MCP bypass | `authorize_principal` & `authorize_mcp_tool` fail closed |
| Self-approval / patch tampering | Authenticated `(issuer, subject)` SoD + exact SHA-256 patch-hash binding |
| Production branch targeting | Fail-closed `NeonBranchClient` (`dev` parent only, production protected) |
| Audit log tampering | Monotonic `seq` + SHA-256 chain + HMAC-SHA256 verification |

## 4. Offline Evaluation Harness (`analytics/evaluation/harness.py`)
- Ground truth lives exclusively in the evaluation layer (zero runtime leakage).
- Evaluates lineage edges (`precision`, `recall`, missed/extra), deterministic RCA (`leading_accuracy`, `svt_accuracy`, `inconclusive_count`), and agentic outcomes (`completed_or_inconclusive`, `invalid_citations_stripped`, `blocked_tool_calls`).

## 5. Offline Limitations
- Live Langfuse, live OIDC IdP JWKS fetching, live Gemini, live Neon, and live GitHub were **not** exercised offline.
- HMAC-signed local JSONL audit logs provide tamper detection under a shared key, not WORM remote storage or per-user asymmetric non-repudiation.

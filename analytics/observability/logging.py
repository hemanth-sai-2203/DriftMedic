"""JSON structured logging with secret redaction and correlation-ID propagation."""

from __future__ import annotations

import contextvars
import json
import logging
import re
import uuid
from datetime import datetime, timezone
from typing import Any

_CORRELATION_ID_CTX: contextvars.ContextVar[str] = contextvars.ContextVar(
    "driftmedic_correlation_id", default=""
)

_SAFE_CORR_RE = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
_SENSITIVE_KEY_RE = re.compile(
    r"(password|passwd|secret|api[_-]?key|token|authorization|cookie|dsn|database[_-]?url|connection[_-]?string|private[_-]?key)",
    re.IGNORECASE,
)
_URI_CREDS_RE = re.compile(r"(postgres(?:ql)?://[^:\s]+:)([^@\s]+)(@)", re.IGNORECASE)
_BEARER_RE = re.compile(r"(Bearer\s+)[A-Za-z0-9._\-+/=]+", re.IGNORECASE)
_QUERY_SECRET_RE = re.compile(
    r"([?&](?:api[_-]?key|key|password|passwd|token|secret)=)([^&\s]+)",
    re.IGNORECASE,
)
_TOKEN_PREFIX_RE = re.compile(
    r"\b(?:AIza[0-9A-Za-z_\-]{20,}|(?:sk|pk)-lf-[0-9A-Za-z_\-]{12,}|sk-[0-9A-Za-z_\-]{20,}|ghp_[0-9A-Za-z]{20,}|github_pat_[0-9A-Za-z_]{20,}|npg_[0-9A-Za-z]{12,})\b"
)


def generate_correlation_id() -> str:
    return f"dm-{uuid.uuid4().hex[:24]}"


def validate_correlation_id(raw: str | None) -> str:
    """Validate an incoming correlation ID or mint a new safe identifier."""
    if raw and _SAFE_CORR_RE.match(raw.strip()):
        return raw.strip()
    return generate_correlation_id()


def set_correlation_id(correlation_id: str) -> contextvars.Token[str]:
    return _CORRELATION_ID_CTX.set(validate_correlation_id(correlation_id))


def get_correlation_id() -> str:
    return _CORRELATION_ID_CTX.get() or ""


def redact_string(value: str) -> str:
    out = _URI_CREDS_RE.sub(r"\1[REDACTED]\3", value)
    out = _BEARER_RE.sub(r"\1[REDACTED]", out)
    out = _QUERY_SECRET_RE.sub(r"\1[REDACTED]", out)
    out = _TOKEN_PREFIX_RE.sub("[REDACTED]", out)
    return out


def redact_sensitive(obj: Any) -> Any:
    """Recursively redact sensitive keys and credential patterns before serialization."""
    if isinstance(obj, dict):
        return {
            str(k): ("[REDACTED]" if _SENSITIVE_KEY_RE.search(str(k)) else redact_sensitive(v))
            for k, v in obj.items()
        }
    if isinstance(obj, (list, tuple)):
        return [redact_sensitive(x) for x in obj]
    if isinstance(obj, str):
        return redact_string(obj)
    return obj


class JSONLogFormatter(logging.Formatter):
    """Compact JSON formatter with automatic redaction and correlation-ID injection."""

    def __init__(self, *, service: str = "driftmedic", environment: str = "development") -> None:
        super().__init__()
        self._service = service
        self._environment = environment

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "service": self._service,
            "environment": self._environment,
            "logger": record.name,
            "message": redact_string(record.getMessage()),
            "correlation_id": getattr(record, "correlation_id", None) or get_correlation_id(),
        }
        for key in (
            "trace_id",
            "incident_id",
            "investigation_id",
            "proposal_id",
            "verification_run_id",
            "operation",
            "duration_ms",
            "status",
            "error_category",
        ):
            val = getattr(record, key, None)
            if val is not None:
                payload[key] = val

        extra_fields = getattr(record, "fields", None)
        if isinstance(extra_fields, dict):
            payload["fields"] = redact_sensitive(extra_fields)

        if record.exc_info:
            payload["exception"] = redact_string(self.formatException(record.exc_info))

        return json.dumps(redact_sensitive(payload), default=str, separators=(",", ":"))


def configure_structured_logger(
    name: str,
    *,
    level: str = "INFO",
    service: str = "driftmedic",
    environment: str = "development",
) -> logging.Logger:
    logger = logging.getLogger(name)
    logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    if not any(isinstance(h.formatter, JSONLogFormatter) for h in logger.handlers):
        handler = logging.StreamHandler()
        handler.setFormatter(JSONLogFormatter(service=service, environment=environment))
        logger.addHandler(handler)
    return logger

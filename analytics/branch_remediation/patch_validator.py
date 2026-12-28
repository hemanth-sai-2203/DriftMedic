"""Controlled SQL/dbt candidate patch validation (SQLGlot + safety guards)."""

from __future__ import annotations

import difflib
import re
from pathlib import PurePosixPath

import sqlglot
from sqlglot import expressions as exp

from analytics.branch_remediation.models import (
    PatchFileChange,
    PatchValidationResult,
    sha256_text,
)

DEFAULT_ALLOWED_PREFIXES = ("analytics/dbt/models/",)
ALLOWED_SUFFIXES = frozenset({".sql"})

DESTRUCTIVE_EXPRESSIONS = tuple(
    cls
    for cls in (
        getattr(exp, "Drop", None),
        getattr(exp, "Delete", None),
        getattr(exp, "TruncateTable", None),
        getattr(exp, "Alter", None),
        getattr(exp, "Grant", None),
        getattr(exp, "Revoke", None),
        getattr(exp, "Insert", None),
        getattr(exp, "Update", None),
        getattr(exp, "Create", None),
        getattr(exp, "Merge", None),
        getattr(exp, "Command", None),
    )
    if cls is not None
)

# Heuristic patterns that can silently hide upstream source faults in downstream SQL
MASKING_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(r"\bCOALESCE\s*\([^,]+,\s*0(?:\.0+)?\s*\)", re.IGNORECASE),
        "Potential NULL masking: COALESCE(col, 0) may hide unexpected upstream NULLs.",
    ),
    (
        re.compile(r"\bWHERE\s+1\s*=\s*0\b", re.IGNORECASE),
        "Potential fault suppression: WHERE 1=0 drops all rows.",
    ),
    (
        re.compile(r"\bWHERE\s+FALSE\b", re.IGNORECASE),
        "Potential fault suppression: WHERE FALSE drops all rows.",
    ),
    (
        re.compile(r"\bLIMIT\s+0\b", re.IGNORECASE),
        "Potential fault suppression: LIMIT 0 empties model output.",
    ),
)

_DBT_JINJA_REF = re.compile(r"\{\{[^}]+\}\}|\{%[^%]+%\}")


def _validate_path(rel_path: str, allowed_prefixes: tuple[str, ...]) -> str | None:
    normalized = rel_path.replace("\\", "/").strip()
    if not normalized or normalized.startswith("/") or ":" in normalized:
        return f"Unsafe absolute or drive-prefixed path: '{rel_path}'."
    p = PurePosixPath(normalized)
    if ".." in p.parts:
        return f"Path traversal rejected: '{rel_path}'."
    if p.suffix.lower() not in ALLOWED_SUFFIXES:
        return f"Disallowed file type '{p.suffix}' for '{rel_path}'. Allowed: {sorted(ALLOWED_SUFFIXES)}."
    if not any(normalized.startswith(prefix) for prefix in allowed_prefixes):
        return f"Path '{rel_path}' is outside allowlisted prefixes: {allowed_prefixes}."
    return None


def _strip_jinja_for_sqlglot(sql: str) -> str:
    """Replace dbt Jinja blocks with safe placeholder identifiers for SQLGlot parsing."""
    return _DBT_JINJA_REF.sub("driftmedic_jinja_ref", sql)


def compute_unified_diff(changes: list[PatchFileChange]) -> str:
    chunks: list[str] = []
    for ch in sorted(changes, key=lambda c: c.relative_path):
        diff = difflib.unified_diff(
            ch.original_content.splitlines(keepends=True),
            ch.proposed_content.splitlines(keepends=True),
            fromfile=f"a/{ch.relative_path}",
            tofile=f"b/{ch.relative_path}",
        )
        chunks.append("".join(diff))
    return "\n".join(chunks)


def validate_candidate_patch(
    changes: list[PatchFileChange],
    *,
    expected_base_commit: str,
    actual_base_commit: str | None = None,
    allowed_prefixes: tuple[str, ...] = DEFAULT_ALLOWED_PREFIXES,
    allow_masking_warnings: bool = True,
) -> PatchValidationResult:
    """Validate candidate dbt SQL file changes deterministically before execution."""
    errors: list[str] = []
    destructive: list[str] = []
    masking: list[str] = []
    file_hashes: dict[str, str] = {}

    if not changes:
        errors.append("Candidate patch contains no file changes.")

    if actual_base_commit is not None and actual_base_commit != expected_base_commit:
        errors.append(
            f"Base commit mismatch: expected '{expected_base_commit}', got '{actual_base_commit}'."
        )

    for ch in sorted(changes, key=lambda c: c.relative_path):
        path_err = _validate_path(ch.relative_path, allowed_prefixes)
        if path_err:
            errors.append(path_err)
            continue

        file_hashes[ch.relative_path] = ch.file_hash()
        sanitized = _strip_jinja_for_sqlglot(ch.proposed_content)
        try:
            stmts = [s for s in sqlglot.parse(sanitized, read="postgres") if s is not None]
        except Exception as exc:
            errors.append(f"SQL parse error in '{ch.relative_path}': {exc}")
            continue

        if not stmts:
            errors.append(f"Empty or comment-only SQL rejected in '{ch.relative_path}'.")
            continue

        for stmt in stmts:
            for node in stmt.walk():
                if isinstance(node, DESTRUCTIVE_EXPRESSIONS):
                    destructive.append(
                        f"Destructive SQL '{type(node).__name__}' disallowed in '{ch.relative_path}'."
                    )

        for pat, msg in MASKING_PATTERNS:
            if pat.search(ch.proposed_content) and not pat.search(ch.original_content):
                masking.append(f"{ch.relative_path}: {msg}")

    if destructive:
        errors.extend(destructive)
    if masking and not allow_masking_warnings:
        errors.extend(masking)

    unified = compute_unified_diff(changes)
    base_hashes = {
        ch.relative_path: sha256_text(ch.original_content)
        for ch in changes
        if ch.relative_path in file_hashes
    }
    patch_hash = sha256_text(
        f"base:{expected_base_commit}\n"
        + "\n".join(
            f"{k}:{base_hashes[k]}->{v}" for k, v in sorted(file_hashes.items())
        )
    )
    risk = "HIGH" if destructive or masking else ("MEDIUM" if len(changes) > 1 else "LOW")
    return PatchValidationResult(
        valid=len(errors) == 0,
        patch_hash=patch_hash,
        unified_diff=unified,
        changed_file_hashes=file_hashes,
        destructive_findings=destructive,
        masking_warnings=masking,
        errors=errors,
        risk_level=risk,
    )

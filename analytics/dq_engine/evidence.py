"""Deterministic evidence artifact writer with SHA-256 checksums."""

from __future__ import annotations

import gzip
import io
import json
from pathlib import Path
from typing import Any

from analytics.fault_injection.isolation import sha256_file

INLINE_EVIDENCE_LIMIT = 50


def store_evidence_rows(
    *,
    name: str,
    rows: list[dict[str, Any]],
    evidence_dir: Path,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Return compact inline evidence or write a compressed checksummed artifact."""
    if len(rows) <= INLINE_EVIDENCE_LIMIT:
        return {"count": len(rows), "sample": rows, "stored_separately": False}, None

    evidence_dir.mkdir(parents=True, exist_ok=True)
    out_path = evidence_dir / f"{name}.jsonl.gz"
    with gzip.GzipFile(filename=out_path, mode="wb", mtime=0) as gz_out:
        with io.TextIOWrapper(gz_out, encoding="utf-8", newline="\n") as fh:
            for row in rows:
                fh.write(json.dumps(row, sort_keys=True, ensure_ascii=False, default=str) + "\n")

    digest = sha256_file(out_path)
    artifact_meta = {
        "name": name,
        "filename": out_path.name,
        "path": str(out_path.resolve()),
        "format": "jsonl.gz",
        "record_count": len(rows),
        "size_bytes": out_path.stat().st_size,
        "sha256": digest,
    }
    ref = {
        "count": len(rows),
        "sample": rows[:5],
        "stored_separately": True,
        "artifact_filename": out_path.name,
        "sha256": digest,
    }
    return ref, artifact_meta

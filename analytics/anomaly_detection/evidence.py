"""Deterministic evidence artifact writer for Phase 12 anomaly detection."""

from __future__ import annotations

import gzip
import io
import json
from pathlib import Path
from typing import Any

from analytics.fault_injection.isolation import sha256_file

INLINE_LIMIT = 50


def write_evidence_artifact(
    *,
    name: str,
    rows: list[dict[str, Any]],
    evidence_dir: Path,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    if len(rows) <= INLINE_LIMIT:
        return {"count": len(rows), "sample": rows, "stored_separately": False}, None
    evidence_dir.mkdir(parents=True, exist_ok=True)
    out = evidence_dir / f"{name}.jsonl.gz"
    with gzip.GzipFile(filename=out, mode="wb", mtime=0) as gz_raw:
        with io.TextIOWrapper(gz_raw, encoding="utf-8", newline="\n") as fh:
            for r in rows:
                fh.write(json.dumps(r, sort_keys=True, ensure_ascii=False, default=str) + "\n")
    sha = sha256_file(out)
    meta = {
        "name": name,
        "filename": out.name,
        "path": str(out.resolve()),
        "record_count": len(rows),
        "sha256": sha,
    }
    ref = {"count": len(rows), "sample": rows[:5], "stored_separately": True, "artifact_filename": out.name, "sha256": sha}
    return ref, meta

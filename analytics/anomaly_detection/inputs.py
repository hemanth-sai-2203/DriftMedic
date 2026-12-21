"""Read-only input loading reusing Phase 10/11 interfaces (zero ground-truth leakage)."""

from __future__ import annotations

import gzip
import json
from pathlib import Path
from typing import Any

from analytics.dq_engine.adapters import (
    load_artifact_input,
    load_baseline_input,
    load_fault_run_input,
)
from analytics.dq_engine.models import EvaluationInput
from analytics.fault_injection.baseline import BaselineBundle, load_baseline_bundle
from analytics.fault_injection.isolation import DEFAULT_BASELINE_DIR, DEFAULT_FAULT_LAB_ROOT, compute_baseline_fingerprint


def load_baseline_bundle_readonly(baseline_dir: Path = DEFAULT_BASELINE_DIR) -> tuple[BaselineBundle, dict[str, Any]]:
    fp = compute_baseline_fingerprint(baseline_dir)
    return load_baseline_bundle(baseline_dir, fp["aggregate_sha256"]), fp


def read_jsonl_gz(path_str: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with gzip.open(Path(path_str), "rt", encoding="utf-8") as fh:
        for line in fh:
            s = line.strip()
            if s:
                rows.append(json.loads(s))
    return rows


def read_json(path_str: str) -> dict[str, Any]:
    return json.loads(Path(path_str).read_text(encoding="utf-8"))


__all__ = [
    "DEFAULT_BASELINE_DIR",
    "DEFAULT_FAULT_LAB_ROOT",
    "EvaluationInput",
    "load_artifact_input",
    "load_baseline_bundle_readonly",
    "load_baseline_input",
    "load_fault_run_input",
    "read_json",
    "read_jsonl_gz",
]

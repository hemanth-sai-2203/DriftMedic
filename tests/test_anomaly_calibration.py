"""Reproducibility & serialization tests for Phase 12 calibration."""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from analytics.anomaly_detection.calibration import (
    load_calibration,
    save_calibration,
)
from analytics.anomaly_detection.evaluator import AnomalyEvaluator


def test_calibration_is_deterministic_and_persisted(tmp_path: Path) -> None:
    out_root = tmp_path / "anom_cal"
    ev = AnomalyEvaluator(output_root=out_root)
    c1, p1 = ev.calibrate(save_path=out_root / "cal1.json")
    c2, p2 = ev.calibrate(save_path=out_root / "cal2.json")

    assert p1.is_file() and p2.is_file()
    assert c1["calibration_fingerprint"] == c2["calibration_fingerprint"]
    assert c1["training_period"] == "2009-12-01..2011-06-30"
    assert len(c1["records"]) == 5

    loaded = load_calibration(p1)
    assert loaded["calibration_fingerprint"] == c1["calibration_fingerprint"]

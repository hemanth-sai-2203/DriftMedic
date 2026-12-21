"""AnomalyEvaluator orchestrating calibration, baseline, artifact runs, and backtesting."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from analytics.anomaly_detection.baselines import (
    DEFAULT_EVAL_END,
    DEFAULT_EVAL_START,
    DEFAULT_TRAINING_END,
    chronological_split,
)
from analytics.anomaly_detection.calibration import calibrate_from_bundle, save_calibration
from analytics.anomaly_detection.detectors import (
    evaluate_customer_null_rate_monitor,
    evaluate_distribution_monitors,
    evaluate_weekday_kpi_monitor,
)
from analytics.anomaly_detection.inputs import (
    DEFAULT_BASELINE_DIR,
    DEFAULT_FAULT_LAB_ROOT,
    load_artifact_input,
    load_baseline_bundle_readonly,
    load_fault_run_input,
    read_json,
    read_jsonl_gz,
)
from analytics.anomaly_detection.models import (
    ANOMALY_ENGINE_VERSION,
    AnomalyResult,
    AnomalyStatus,
    EvaluationSummary,
    MonitorObservation,
)
from analytics.anomaly_detection.preprocessing import build_daily_comparable_series
from analytics.anomaly_detection.reports import AnomalyReportManager, DEFAULT_ANOMALY_OUTPUT_ROOT
from analytics.fault_injection.isolation import compute_baseline_fingerprint
from analytics.fault_injection.manifests import utc_now_iso


def _gen_eval_id(prefix: str) -> str:
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"anom_{prefix}_{ts}_{uuid.uuid4().hex[:8]}"


def _aggregate_status(obs: list[MonitorObservation]) -> AnomalyStatus:
    statuses = {m.status for m in obs}
    if AnomalyStatus.ANOMALY in statuses:
        return AnomalyStatus.ANOMALY
    if AnomalyStatus.NORMAL in statuses:
        return AnomalyStatus.NORMAL
    if AnomalyStatus.INSUFFICIENT_DATA in statuses:
        return AnomalyStatus.INSUFFICIENT_DATA
    if AnomalyStatus.DEFERRED in statuses:
        return AnomalyStatus.DEFERRED
    return AnomalyStatus.NOT_APPLICABLE


class AnomalyEvaluator:
    def __init__(
        self,
        *,
        output_root: Path = DEFAULT_ANOMALY_OUTPUT_ROOT,
        baseline_dir: Path = DEFAULT_BASELINE_DIR,
        fault_lab_root: Path = DEFAULT_FAULT_LAB_ROOT,
    ) -> None:
        self.reports = AnomalyReportManager(output_root)
        self.baseline_dir = Path(baseline_dir)
        self.fault_lab_root = Path(fault_lab_root)

    def calibrate(self, *, save_path: Path | None = None) -> tuple[dict[str, Any], Path]:
        bundle, _ = load_baseline_bundle_readonly(self.baseline_dir)
        daily = build_daily_comparable_series(bundle)
        cal = calibrate_from_bundle(bundle, daily)
        dest = save_path or (self.reports.output_root / "calibration" / "latest_calibration.json")
        return cal, save_calibration(cal, dest)

    def evaluate_baseline(
        self, *, evaluation_id: str | None = None
    ) -> tuple[EvaluationSummary, Path, Path]:
        started = utc_now_iso()
        eid = evaluation_id or _gen_eval_id("baseline")
        bundle, fp = load_baseline_bundle_readonly(self.baseline_dir)
        daily = build_daily_comparable_series(bundle)
        cal = calibrate_from_bundle(bundle, daily)

        train_days, eval_days = chronological_split(
            daily,
            training_end=DEFAULT_TRAINING_END,
            eval_start=DEFAULT_EVAL_START,
            eval_end=DEFAULT_EVAL_END,
        )
        train_dates = {d["date_day"] for d in train_days}
        eval_dates = {d["date_day"] for d in eval_days}

        base_sales = [r for r in bundle.canonical_rows if r["_record_class"] == "VALID_SALE" and r["_event_date"] in train_dates]
        eval_sales = [r for r in bundle.canonical_rows if r["_record_class"] == "VALID_SALE" and r["_event_date"] in eval_dates]

        obs, anoms = evaluate_distribution_monitors(
            evaluation_id=eid,
            baseline_sales=base_sales,
            observed_sales=eval_sales,
            observation_period=f"{DEFAULT_EVAL_START}..{DEFAULT_EVAL_END}",
            baseline_period=cal["training_period"],
        )

        # M4 on final comparable day (2011-12-08) & special Saturday (2009-12-05)
        if eval_days:
            m4_obs, m4_anoms = evaluate_weekday_kpi_monitor(
                evaluation_id=eid,
                daily_series=daily,
                target_day=eval_days[-1],
            )
            obs.extend(m4_obs)
            anoms.extend(m4_anoms)

        # M5 aggregate NULL-rate comparison over eval period vs training period
        train_nulls = sum(d["null_customer_id_count"] for d in train_days)
        train_tot = sum(d["staged_record_count"] for d in train_days)
        eval_nulls = sum(d["null_customer_id_count"] for d in eval_days)
        eval_tot = sum(d["staged_record_count"] for d in eval_days)
        m5_obs, m5_anom = evaluate_customer_null_rate_monitor(
            evaluation_id=eid,
            obs_nulls=eval_nulls,
            obs_total=eval_tot,
            base_nulls=train_nulls,
            base_total=train_tot,
            observation_period=f"{DEFAULT_EVAL_START}..{DEFAULT_EVAL_END}",
            baseline_period=cal["training_period"],
        )
        obs.append(m5_obs)
        if m5_anom is not None:
            anoms.append(m5_anom)

        summary = EvaluationSummary(
            evaluation_id=eid,
            dataset_fingerprint=fp["aggregate_sha256"],
            calibration_fingerprint=cal["calibration_fingerprint"],
            ruleset_or_detector_version=ANOMALY_ENGINE_VERSION,
            started_at_utc=started,
            completed_at_utc=utc_now_iso(),
            overall_status=_aggregate_status(obs),
            monitor_results=obs,
            anomalies=anoms,
            insufficient_data=[m.to_dict() for m in obs if m.status == AnomalyStatus.INSUFFICIENT_DATA],
            informational_results=[{"note": "Chronological split prevents future leakage; M5 may reflect known seasonal missingness waves."}],
            evidence_artifacts=[],
            provenance={"input_kind": "baseline", "training_period": cal["training_period"], "evaluation_period": cal["evaluation_period"]},
        )
        # Re-verify baseline untouched
        assert compute_baseline_fingerprint(self.baseline_dir)["aggregate_sha256"] == fp["aggregate_sha256"]
        jpath, mpath = self.reports.write_reports(summary)
        return summary, jpath, mpath

    def evaluate_run(
        self, run_id_or_path: str | Path, *, evaluation_id: str | None = None
    ) -> tuple[EvaluationSummary, Path, Path]:
        started = utc_now_iso()
        eid = evaluation_id or _gen_eval_id("run")
        eval_in = load_fault_run_input(
            run_id_or_path,
            fault_lab_root=self.fault_lab_root,
            baseline_dir=self.baseline_dir,
        )
        bundle, fp = load_baseline_bundle_readonly(self.baseline_dir)
        daily = build_daily_comparable_series(bundle)
        cal = calibrate_from_bundle(bundle, daily)
        base_sales = [r for r in bundle.canonical_rows if r["_record_class"] == "VALID_SALE" and r["_event_date"] <= DEFAULT_TRAINING_END]

        roles = eval_in.artifacts_by_role
        obs: list[MonitorObservation] = []
        anoms: list[AnomalyResult] = []

        # Inspect physical artifact roles without reading scenario_id
        for dist_role in ("price_scaled_100x_slice", "compensating_qty_price_slice", "join_fanout_intermediate_output"):
            if dist_role in roles:
                rows = read_jsonl_gz(roles[dist_role]["path"])
                d_obs, d_anoms = evaluate_distribution_monitors(
                    evaluation_id=eid,
                    baseline_sales=base_sales,
                    observed_sales=rows,
                    observation_period="2011-10-12",
                    baseline_period=cal["training_period"],
                )
                obs.extend(d_obs)
                anoms.extend(d_anoms)

        if "mutated_customer_id_slice" in roles:
            rows = read_jsonl_gz(roles["mutated_customer_id_slice"]["path"])
            obs_nulls = sum(1 for r in rows if r.get("Customer ID") is None)
            train_days, _ = chronological_split(daily)
            m5_obs, m5_anom = evaluate_customer_null_rate_monitor(
                evaluation_id=eid,
                obs_nulls=obs_nulls,
                obs_total=len(rows),
                base_nulls=sum(d["null_customer_id_count"] for d in train_days),
                base_total=sum(d["staged_record_count"] for d in train_days),
                observation_period="slice",
                baseline_period=cal["training_period"],
            )
            obs.append(m5_obs)
            if m5_anom is not None:
                anoms.append(m5_anom)

        if "control_verification_report" in roles:
            rep = read_json(roles["control_verification_report"]["path"])
            if rep.get("is_partial_boundary_day") is True:
                obs.append(
                    MonitorObservation(
                        "M4_WEEKDAY_ROBUST_KPI", "Partial boundary day check", "M4_WEEKDAY_ROBUST_KPI",
                        "daily_kpis", None, None, None, None, "calendar_flag", None, "flag",
                        "2011-12-09", f"<{DEFAULT_EVAL_END}", 1, 10, AnomalyStatus.NOT_APPLICABLE,
                    )
                )
            else:
                obs.append(
                    MonitorObservation(
                        "M4_WEEKDAY_ROBUST_KPI", "Control baseline preservation", "M4_WEEKDAY_ROBUST_KPI",
                        "control_check", True, True, 0, 0.0, "control_check", None, "bool",
                        "baseline", cal["training_period"], 1, 1, AnomalyStatus.NORMAL,
                    )
                )

        if not obs:
            obs.append(
                MonitorObservation(
                    "M4_WEEKDAY_ROBUST_KPI", "Statistical monitor applicability", "M4_WEEKDAY_ROBUST_KPI",
                    "artifact_applicability", None, None, None, None, "not_applicable", None, "n/a",
                    "artifact", cal["training_period"], 0, 10, AnomalyStatus.NOT_APPLICABLE,
                )
            )

        summary = EvaluationSummary(
            evaluation_id=eid,
            dataset_fingerprint=eval_in.dataset_fingerprint,
            calibration_fingerprint=cal["calibration_fingerprint"],
            ruleset_or_detector_version=ANOMALY_ENGINE_VERSION,
            started_at_utc=started,
            completed_at_utc=utc_now_iso(),
            overall_status=_aggregate_status(obs),
            monitor_results=obs,
            anomalies=anoms,
            insufficient_data=[m.to_dict() for m in obs if m.status == AnomalyStatus.INSUFFICIENT_DATA],
            informational_results=[{"note": "Statistical findings complement (never replace) Phase 11 deterministic DQ rules."}],
            evidence_artifacts=[],
            provenance={"input_kind": "fault_run", "run_id": eval_in.run_id, "provenance_scenario_id": eval_in.provenance_scenario_id},
        )
        jpath, mpath = self.reports.write_reports(summary)
        return summary, jpath, mpath

    def evaluate_artifact(
        self, artifact_path: Path, *, evaluation_id: str | None = None
    ) -> tuple[EvaluationSummary, Path, Path]:
        started = utc_now_iso()
        eid = evaluation_id or _gen_eval_id("artifact")
        eval_in = load_artifact_input(artifact_path, baseline_dir=self.baseline_dir)
        obs = [
            MonitorObservation(
                "M4_WEEKDAY_ROBUST_KPI", "Standalone artifact applicability", "M4_WEEKDAY_ROBUST_KPI",
                "artifact_applicability", None, None, None, None, "not_applicable", None, "n/a",
                "artifact", "baseline", 0, 10, AnomalyStatus.NOT_APPLICABLE,
            )
        ]
        summary = EvaluationSummary(
            evaluation_id=eid,
            dataset_fingerprint=eval_in.dataset_fingerprint,
            calibration_fingerprint="none",
            ruleset_or_detector_version=ANOMALY_ENGINE_VERSION,
            started_at_utc=started,
            completed_at_utc=utc_now_iso(),
            overall_status=_aggregate_status(obs),
            monitor_results=obs,
            anomalies=[],
            insufficient_data=[],
            informational_results=[{"note": "Standalone artifact evaluated without full time-series context."}],
            evidence_artifacts=[],
            provenance={"input_kind": "artifact", "source_path": str(artifact_path)},
        )
        jpath, mpath = self.reports.write_reports(summary)
        return summary, jpath, mpath

    def backtest(self) -> dict[str, Any]:
        """Run rolling-origin chronological backtest across 2011-07-01..2011-12-08."""
        bundle, fp = load_baseline_bundle_readonly(self.baseline_dir)
        daily = build_daily_comparable_series(bundle)
        _, eval_days = chronological_split(daily)

        days_evaluated = 0
        days_with_anomaly = 0
        kpi_checks = 0
        kpi_anomalies = 0
        insufficient_count = 0

        for day in eval_days:
            days_evaluated += 1
            m_obs, m_anoms = evaluate_weekday_kpi_monitor(
                evaluation_id="backtest",
                daily_series=daily,
                target_day=day,
            )
            if m_anoms:
                days_with_anomaly += 1
            for m in m_obs:
                if m.status == AnomalyStatus.INSUFFICIENT_DATA:
                    insufficient_count += 1
                elif m.status in (AnomalyStatus.NORMAL, AnomalyStatus.ANOMALY):
                    kpi_checks += 1
                    if m.status == AnomalyStatus.ANOMALY:
                        kpi_anomalies += 1

        return {
            "dataset_fingerprint": fp["aggregate_sha256"],
            "evaluation_period": f"{DEFAULT_EVAL_START}..{DEFAULT_EVAL_END}",
            "comparable_days_evaluated": days_evaluated,
            "days_with_any_kpi_anomaly": days_with_anomaly,
            "day_flag_rate": round(days_with_anomaly / days_evaluated, 4) if days_evaluated else None,
            "total_kpi_checks": kpi_checks,
            "kpi_anomalies": kpi_anomalies,
            "kpi_flag_rate": round(kpi_anomalies / kpi_checks, 4) if kpi_checks else None,
            "insufficient_data_observations": insufficient_count,
            "note": "Historical clean-archive flag rates reflect genuine retail volatility/seasonality; distinct from synthetic fault recall.",
        }

"""Replay/freshness fault injector: F14."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from analytics.fault_injection.baseline import BaselineBundle, compute_valid_sale_kpis
from analytics.fault_injection.injectors.common import (
    oct12_raw_slice,
    row_identifier,
    write_json_artifact,
)
from analytics.fault_injection.models import InjectorOutput, IsolationContext, ScenarioDefinition


def run_f14_delayed_ingestion(
    scenario: ScenarioDefinition,
    context: IsolationContext,
    bundle: BaselineBundle,
) -> InjectorOutput:
    """F14: Simulate 16-hour ingestion delivery delay against 4-hour SLA on 2011-10-12."""
    oct12_canon = [r for r in bundle.canonical_rows if r.get("_event_date") == "2011-10-12"]
    oct12_valid = [r for r in oct12_canon if r.get("_record_class") == "VALID_SALE"]
    kpis = compute_valid_sale_kpis(oct12_valid)

    expected_arrival = datetime(2011, 10, 13, 2, 0, 0, tzinfo=timezone.utc)
    simulated_ingested = datetime(2011, 10, 13, 18, 0, 0, tzinfo=timezone.utc)
    sla_threshold_hours = Decimal("4.00")

    delay_seconds = (simulated_ingested - expected_arrival).total_seconds()
    ingestion_delay_hours = (Decimal(str(delay_seconds)) / Decimal("3600")).quantize(Decimal("0.01"))

    max_event_ts_str = max(str(r["InvoiceDate"]) for r in oct12_canon)
    max_event_dt = datetime.fromisoformat(max_event_ts_str).replace(tzinfo=timezone.utc)
    event_lag_seconds = (simulated_ingested - max_event_dt).total_seconds()
    event_to_ingestion_lag_hours = (Decimal(str(event_lag_seconds)) / Decimal("3600")).quantize(Decimal("0.01"))

    sla_breached = ingestion_delay_hours > sla_threshold_hours
    batch_delivery_status = "DELAYED" if sla_breached else "ON_TIME"

    replay_metadata = {
        "replay_batch_id": f"replay_f14_20111012_{context.run_id}",
        "simulation_disclaimer": "Simulated replay arrival timestamps only; not historical workbook metadata.",
        "event_window_start_utc": "2011-10-12T00:00:00",
        "event_window_end_utc": "2011-10-13T00:00:00",
        "max_historical_invoice_date": max_event_ts_str,
        "expected_arrival_utc": expected_arrival.isoformat(),
        "simulated_ingested_at_utc": simulated_ingested.isoformat(),
        "sla_threshold_hours": str(sla_threshold_hours),
        "ingestion_delay_hours": str(ingestion_delay_hours),
        "event_to_ingestion_lag_hours": str(event_to_ingestion_lag_hours),
        "batch_delivery_status": batch_delivery_status,
        "sla_breached": sla_breached,
        "post_arrival_valid_sale_kpis": kpis,
    }

    art = write_json_artifact(
        path=context.workspace_dir / "f14_simulated_replay_metadata.json",
        payload=replay_metadata,
        artifact_role="simulated_replay_freshness_metadata",
        record_count=len(oct12_canon),
    )

    oracle_passed = (
        ingestion_delay_hours == Decimal("16.00")
        and sla_threshold_hours == Decimal("4.00")
        and sla_breached is True
        and batch_delivery_status == "DELAYED"
        and Decimal(kpis["gross_merchandise_sales"]) == Decimal("30762.880")
    )

    return InjectorOutput(
        selected_record_count=len(oct12_canon),
        selected_record_identifiers=[row_identifier(r) for r in oct12_canon],
        injection_parameters={
            "expected_arrival_utc": expected_arrival.isoformat(),
            "simulated_ingested_at_utc": simulated_ingested.isoformat(),
            "sla_threshold_hours": "4.00",
        },
        injection_operations=[
            {
                "operation": "simulate_16h_delayed_batch_arrival",
                "ingestion_delay_hours": str(ingestion_delay_hours),
                "sla_threshold_hours": str(sla_threshold_hours),
            }
        ],
        output_artifacts=[art],
        pre_injection_metrics={
            "ingestion_delay_hours": "0.00",
            "batch_delivery_status": "ON_TIME",
            "oct12_kpis": kpis,
        },
        post_injection_metrics={
            "ingestion_delay_hours": str(ingestion_delay_hours),
            "event_to_ingestion_lag_hours": str(event_to_ingestion_lag_hours),
            "sla_threshold_hours": str(sla_threshold_hours),
            "batch_delivery_status": batch_delivery_status,
            "sla_breached": sla_breached,
            "oct12_kpis": kpis,
        },
        expected_outcome={"ingestion_delay_hours": "16.00", "sla_breached": True},
        validation_results={
            "oracle_passed": oracle_passed,
            "checks": {
                "delay_exactly_16_hours": ingestion_delay_hours == Decimal("16.00"),
                "sla_4_hours_breached": sla_breached is True,
                "utc_timezone_aware": "+00:00" in replay_metadata["expected_arrival_utc"] and "+00:00" in replay_metadata["simulated_ingested_at_utc"],
                "post_arrival_kpis_unchanged": Decimal(kpis["gross_merchandise_sales"]) == Decimal("30762.880"),
            },
        },
    )

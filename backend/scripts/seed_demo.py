"""Idempotent synthetic demo seeder for public portfolio deployments.

Never drops, truncates, or resets existing tables. Uses `external_id` checks
so running the script repeatedly is safe.
"""

from __future__ import annotations

from backend.app.core.database import SessionLocal
from backend.app.models.incident import Incident, IncidentSeverity
from backend.app.schemas.incident import EvidenceCreate, IncidentCreate
from backend.app.services import incident_service as svc
from sqlalchemy import select


def seed_demo_data() -> None:
    with SessionLocal() as db:
        ext_id = "demo-inc-price-scale-001"
        existing = db.execute(
            select(Incident).where(Incident.external_id == ext_id)
        ).scalar_one_or_none()
        if existing is not None:
            print(f"Demo incident '{ext_id}' already present; skipping.")
            return

        inc = svc.create_incident(
            db,
            IncidentCreate(
                external_id=ext_id,
                title="[DEMO] Staging price precision regression",
                description=(
                    "Synthetic portfolio incident showing non-positive price records "
                    "flagged by Phase 11 DQ rules with downstream lineage to daily KPIs."
                ),
                source_pipeline="online_retail_ii",
                severity=IncidentSeverity.HIGH,
                priority=2,
                actor="demo_seeder",
            ),
        )
        svc.attach_evidence(
            db,
            inc.id,
            EvidenceCreate(
                evidence_key="demo-dq-price-positive-001",
                evidence_source="phase11_dq",
                evidence_type="dq_rule_result",
                reference_id="DQ_G5_VALID_SALE_POSITIVE_PRICE",
                relation_name="raw.online_retail_ii",
                column_name="price",
                payload={
                    "rule_id": "DQ_G5_VALID_SALE_POSITIVE_PRICE",
                    "metric_group": "GROUP_5_INVALID_PRICE",
                    "rule_name": "Valid unit prices must be strictly positive",
                    "status": "FAIL",
                    "severity": "HIGH",
                    "observed_value": 12,
                    "expected_value": 0,
                    "explanation": "Synthetic demo: 12 non-positive unit prices detected.",
                },
                provenance={"source": "synthetic_demo_seeder"},
                actor="demo_seeder",
            ),
        )
        svc.run_and_persist_analysis(
            db,
            inc.id,
            actor="demo_seeder",
            dbt_project_dir="analytics/dbt",
        )
        print(f"Seeded demo incident '{ext_id}' (id={inc.id}) with deterministic RCA.")


if __name__ == "__main__":
    seed_demo_data()

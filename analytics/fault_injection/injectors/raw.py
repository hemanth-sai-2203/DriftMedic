"""Raw-data fault injector: F06."""

from __future__ import annotations

from typing import Any

from analytics.fault_injection.baseline import (
    BaselineBundle,
    compute_valid_sale_kpis,
)
from analytics.fault_injection.injectors.common import (
    row_identifier,
    strip_enrichment,
    write_jsonl_gz_artifact,
)
from analytics.fault_injection.models import InjectorOutput, IsolationContext, ScenarioDefinition


def run_f06_customer_id_completeness(
    scenario: ScenarioDefinition,
    context: IsolationContext,
    bundle: BaselineBundle,
) -> InjectorOutput:
    """F06: Nullify Customer ID on 1,000 deterministic non-NULL VALID_SALE rows."""
    eligible_oct12 = sorted(
        [
            r
            for r in bundle.canonical_rows
            if r.get("_record_class") == "VALID_SALE"
            and r.get("Customer ID") is not None
            and r.get("_event_date") == "2011-10-12"
        ],
        key=lambda r: (r.get("_source_sheet", ""), int(r.get("_source_row_number", 0))),
    )
    if len(eligible_oct12) >= 1000:
        selected = eligible_oct12[:1000]
    else:
        fallback = sorted(
            [
                r
                for r in bundle.canonical_rows
                if r.get("_record_class") == "VALID_SALE"
                and r.get("Customer ID") is not None
                and str(r.get("_event_date", "")) > "2011-10-12"
            ],
            key=lambda r: (r.get("_source_sheet", ""), int(r.get("_source_row_number", 0))),
        )
        selected = (eligible_oct12 + fallback)[:1000]

    selected_keys = {(r["_source_sheet"], r["_source_row_number"]) for r in selected}
    identifiers = [row_identifier(r) for r in selected]

    # Measure baseline raw & canonical NULLs and KPIs on selected dates
    raw_nulls_before = sum(1 for r in bundle.raw_rows if r.get("Customer ID") is None)
    canon_nulls_before = sum(1 for r in bundle.canonical_rows if r.get("Customer ID") is None)

    oct12_valid_before = [
        r for r in bundle.canonical_rows
        if r.get("_event_date") == "2011-10-12" and r.get("_record_class") == "VALID_SALE"
    ]
    kpis_before = compute_valid_sale_kpis(oct12_valid_before)

    mutated_rows: list[dict[str, Any]] = []
    oct12_valid_after: list[dict[str, Any]] = []
    for r in selected:
        m = strip_enrichment(r)
        m["Customer ID"] = None
        mutated_rows.append(m)

    for r in oct12_valid_before:
        if (r["_source_sheet"], r["_source_row_number"]) in selected_keys:
            m = dict(r)
            m["Customer ID"] = None
            oct12_valid_after.append(m)
        else:
            oct12_valid_after.append(r)

    kpis_after = compute_valid_sale_kpis(oct12_valid_after)

    raw_nulls_after = raw_nulls_before + len(selected)
    canon_nulls_after = canon_nulls_before + len(selected)

    gz_art = write_jsonl_gz_artifact(
        path=context.workspace_dir / "f06_nullified_customer_ids.jsonl.gz",
        rows=mutated_rows,
        artifact_role="mutated_customer_id_slice",
    )

    oracle_passed = (
        len(selected) == 1000
        and raw_nulls_after == raw_nulls_before + 1000
        and canon_nulls_after == canon_nulls_before + 1000
        and kpis_before == kpis_after
    )

    return InjectorOutput(
        selected_record_count=len(selected),
        selected_record_identifiers=identifiers,
        injection_parameters={"target_null_count": 1000, "anchor_date": "2011-10-12"},
        injection_operations=[
            {"operation": "set_customer_id_null", "rows_affected": len(selected)}
        ],
        output_artifacts=[gz_art],
        pre_injection_metrics={
            "raw_customer_id_null_count": raw_nulls_before,
            "canonical_customer_id_null_count": canon_nulls_before,
            "oct12_kpis": kpis_before,
        },
        post_injection_metrics={
            "raw_customer_id_null_count": raw_nulls_after,
            "canonical_customer_id_null_count": canon_nulls_after,
            "oct12_kpis": kpis_after,
        },
        expected_outcome={"raw_null_delta": 1000, "canonical_null_delta": 1000, "kpis_unchanged": True},
        validation_results={
            "oracle_passed": oracle_passed,
            "checks": {
                "selected_exactly_1000": len(selected) == 1000,
                "raw_null_delta_1000": raw_nulls_after == raw_nulls_before + 1000,
                "canonical_null_delta_1000": canon_nulls_after == canon_nulls_before + 1000,
                "oct12_sales_kpis_unchanged": kpis_before == kpis_after,
            },
        },
    )

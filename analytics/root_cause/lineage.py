"""Verified, deterministic data-lineage graph from raw Excel through Phase 12 monitors.

Never fabricates missing lineage: unverified or unavailable segments are flagged
explicitly with verified=False and availability='UNAVAILABLE'.
"""

from __future__ import annotations

from analytics.root_cause.models import LineageEdge, LineageGraph, LineageNode


def _base_source_to_staging_nodes() -> tuple[list[LineageNode], list[LineageEdge]]:
    nodes = [
        LineageNode(
            node_id="src_workbook",
            layer="source_data",
            name="UCI Online Retail II Workbook",
            artifact_ref="data/raw/online_retail_II.xlsx",
            columns=["Invoice", "StockCode", "Description", "Quantity", "InvoiceDate", "Price", "Customer ID", "Country"],
        ),
        LineageNode(
            node_id="extract_phase3",
            layer="extraction",
            name="Phase 3 Raw JSONL.GZ Extracts",
            artifact_ref="analytics/ingest_online_retail_ii.py -> data/processed/raw/online_retail_ii/",
            columns=["Invoice", "StockCode", "Description", "Quantity", "InvoiceDate", "Price", "Customer ID", "Country", "_source_sheet", "_source_row_number"],
        ),
        LineageNode(
            node_id="raw_table",
            layer="raw_warehouse",
            name="raw.online_retail_ii",
            artifact_ref="infrastructure/postgres/001_warehouse_schema.sql",
            columns=["raw_record_id", "batch_id", "source_sheet", "source_row_number", "invoice", "stock_code", "description", "quantity", "invoice_date", "price", "customer_id", "country", "loaded_at_utc"],
        ),
        LineageNode(
            node_id="stg_audit",
            layer="staging_audit",
            name="staging.stg_online_retail_ii__source_audit",
            artifact_ref="analytics/dbt/models/staging/stg_online_retail_ii__source_audit.sql",
            columns=["invoice_normalized", "stock_code_normalized", "event_date", "source_authority_status", "exact_duplicate_rank", "is_exact_duplicate"],
        ),
        LineageNode(
            node_id="stg_canonical",
            layer="staging",
            name="staging.stg_online_retail_ii",
            artifact_ref="analytics/dbt/models/staging/stg_online_retail_ii.sql",
            columns=["invoice", "stock_code", "quantity", "price", "customer_id", "country", "event_date", "record_class", "stockcode_status"],
        ),
    ]
    edges = [
        LineageEdge("src_workbook", "extract_phase3", "Read-only streaming openpyxl extraction (no dedup/normalization)"),
        LineageEdge("extract_phase3", "raw_table", "Idempotent COPY bulk load via analytics/load_online_retail_ii.py"),
        LineageEdge("raw_table", "stg_audit", "Sheet authority cutoff (2010-12-01) + exact 8-column duplicate ranking"),
        LineageEdge("stg_audit", "stg_canonical", "Retain AUTHORITATIVE & exact_duplicate_rank=1 + 7-class YAML precedence"),
    ]
    return nodes, edges


def build_lineage_for_monitor(monitor_id: str, metric_name: str) -> LineageGraph:
    """Return the exact verified lineage chain for a Phase 12 monitor and metric."""
    nodes, edges = _base_source_to_staging_nodes()
    unavailable: list[str] = []

    if monitor_id == "M1_INVOICE_REVENUE_DISTRIBUTION":
        nodes.extend(
            [
                LineageNode(
                    "int_invoice", "intermediate", "int_online_retail_ii__invoice_metrics",
                    "analytics/dbt/models/intermediate/int_online_retail_ii__invoice_metrics.sql",
                    ["invoice_normalized", "event_date", "invoice_merchandise_revenue", "transaction_line_count", "gross_quantity_sold"],
                ),
                LineageNode(
                    "monitor_m1", "monitor", "M1_INVOICE_REVENUE_DISTRIBUTION",
                    "analytics/anomaly_detection/detectors.py",
                    ["invoice_revenue_psi", "top1_invoice_share"],
                ),
            ]
        )
        edges.extend(
            [
                LineageEdge("stg_canonical", "int_invoice", "Filter VALID_SALE; SUM(quantity * price) grouped by invoice_normalized"),
                LineageEdge("int_invoice", "monitor_m1", "Empirical quantiles, top-1 share, and PSI vs chronological calibration"),
            ]
        )

    elif monitor_id == "M2_QUANTITY_DISTRIBUTION":
        nodes.append(
            LineageNode(
                "monitor_m2", "monitor", "M2_QUANTITY_DISTRIBUTION",
                "analytics/anomaly_detection/detectors.py",
                ["quantity_psi"],
            )
        )
        edges.append(
            LineageEdge("stg_canonical", "monitor_m2", "Filter VALID_SALE; integer Quantity empirical quantiles & PSI")
        )

    elif monitor_id == "M3_UNIT_PRICE_DISTRIBUTION":
        nodes.append(
            LineageNode(
                "monitor_m3", "monitor", "M3_UNIT_PRICE_DISTRIBUTION",
                "analytics/anomaly_detection/detectors.py",
                ["unit_price_psi"],
            )
        )
        edges.append(
            LineageEdge("stg_canonical", "monitor_m3", "Filter VALID_SALE; exact Decimal Price quantiles & PSI (malformed excluded & counted)")
        )

    elif monitor_id == "M4_WEEKDAY_ROBUST_KPI":
        nodes.extend(
            [
                LineageNode(
                    "int_kpis", "intermediate", "int_online_retail_ii__daily_kpi_components",
                    "analytics/dbt/models/intermediate/int_online_retail_ii__daily_kpi_components.sql",
                    ["event_date", "gross_merchandise_sales", "return_value", "invoice_count", "transaction_line_count", "gross_quantity_sold", "average_invoice_value"],
                ),
                LineageNode(
                    "mart_kpis", "mart", "marts.fct_daily_retail_kpis",
                    "analytics/dbt/models/marts/fct_daily_retail_kpis.sql",
                    ["date_day", metric_name, "is_full_day_comparable", "closure_status"],
                ),
                LineageNode(
                    "monitor_m4", "monitor", "M4_WEEKDAY_ROBUST_KPI",
                    "analytics/anomaly_detection/detectors.py",
                    [metric_name, "mad_robust_z"],
                ),
            ]
        )
        edges.extend(
            [
                LineageEdge("stg_canonical", "int_kpis", "Daily aggregation of VALID_SALE and CANCELLATION_RETURN components"),
                LineageEdge("int_kpis", "mart_kpis", "Join marts.dim_trading_calendar (excludes closures & partial boundary 2011-12-09)"),
                LineageEdge("mart_kpis", "monitor_m4", "Causal weekday-aware Median/MAD robust z-score (date_day < target_date)"),
            ]
        )

    elif monitor_id == "M5_CUSTOMER_ID_NULL_RATE":
        nodes.append(
            LineageNode(
                "monitor_m5", "monitor", "M5_CUSTOMER_ID_NULL_RATE",
                "analytics/anomaly_detection/detectors.py",
                ["customer_id_null_rate", "two_proportion_z"],
            )
        )
        edges.append(
            LineageEdge("stg_canonical", "monitor_m5", "Canonical Customer ID NULL count / total staged records -> two-proportion z-test")
        )

    else:
        nodes.append(
            LineageNode(
                f"unknown_{monitor_id}", "monitor", monitor_id, None, [metric_name],
                verified=False, availability="UNAVAILABLE",
            )
        )
        edges.append(
            LineageEdge("stg_canonical", f"unknown_{monitor_id}", "Unmapped monitor lineage", verified=False)
        )
        unavailable.append(f"No verified lineage mapping registered for monitor '{monitor_id}'.")

    # Add explicit upstream limitation note (no parent ERP/catalog system exists in repo)
    nodes.append(
        LineageNode(
            "upstream_erp_unknown", "external_upstream", "Source ERP / POS Origin System", None, [],
            verified=False, availability="UNAVAILABLE",
        )
    )
    edges.append(
        LineageEdge("upstream_erp_unknown", "src_workbook", "External export outside repository boundary", verified=False)
    )
    unavailable.append("Upstream ERP/POS generation pipeline prior to UCI Excel export is outside repository scope.")

    return LineageGraph(
        target_monitor_id=monitor_id,
        target_metric_name=metric_name,
        nodes=nodes,
        edges=edges,
        complete=False,
        unavailable_segments=unavailable,
    )

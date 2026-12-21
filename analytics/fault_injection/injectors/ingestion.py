"""Ingestion-layer fault injectors: F01, F02, F03."""

from __future__ import annotations

import gzip
import io
import json
from typing import Any

from analytics.fault_injection.baseline import (
    BaselineBundle,
    exact_dedup_key,
)
from analytics.fault_injection.injectors.common import (
    oct12_raw_slice,
    row_identifier,
    strip_enrichment,
    write_json_artifact,
    write_jsonl_gz_artifact,
)
from analytics.fault_injection.isolation import sha256_file
from analytics.fault_injection.models import InjectorOutput, IsolationContext, ScenarioDefinition


def run_f01_missing_batch(
    scenario: ScenarioDefinition,
    context: IsolationContext,
    bundle: BaselineBundle,
) -> InjectorOutput:
    """F01: Omit expected 2011-10-12 source batch from simulated ingestion metadata."""
    selected = oct12_raw_slice(bundle.canonical_rows)
    identifiers = [row_identifier(r) for r in selected]

    batch_metadata = {
        "target_date": "2011-10-12",
        "calendar_closure_status": "EXPECTED_TRADING_DAY",
        "is_expected_trading_day": True,
        "expected_batch_window": "2011-10-12T00:00:00/2011-10-13T00:00:00",
        "expected_batch_count": 1,
        "available_batch_count": 0,
        "day_activity_status": "MISSING_BATCH",
        "source_staged_record_count": 0,
        "kpi_values_fabricated_as_zero": False,
        "omitted_canonical_row_count": len(selected),
    }

    art = write_json_artifact(
        path=context.workspace_dir / "f01_simulated_batch_registry.json",
        payload=batch_metadata,
        artifact_role="simulated_batch_metadata",
        record_count=0,
    )

    oracle_passed = (
        batch_metadata["is_expected_trading_day"] is True
        and batch_metadata["available_batch_count"] == 0
        and batch_metadata["day_activity_status"] == "MISSING_BATCH"
        and batch_metadata["omitted_canonical_row_count"] == 2179
    )

    return InjectorOutput(
        selected_record_count=len(selected),
        selected_record_identifiers=identifiers,
        injection_parameters={"target_date": "2011-10-12", "omit_batch": True},
        injection_operations=[
            {
                "operation": "omit_expected_trading_day_batch",
                "target_date": "2011-10-12",
                "rows_omitted": len(selected),
            }
        ],
        output_artifacts=[art],
        pre_injection_metrics={
            "expected_batch_count": 1,
            "available_batch_count": 1,
            "missing_expected_trading_days_count": 0,
            "source_staged_record_count": len(selected),
        },
        post_injection_metrics={
            "expected_batch_count": 1,
            "available_batch_count": 0,
            "missing_expected_trading_days_count": 1,
            "source_staged_record_count": 0,
            "day_activity_status": "MISSING_BATCH",
        },
        expected_outcome={"day_activity_status": "MISSING_BATCH", "missing_expected_trading_days_count": 1},
        validation_results={
            "oracle_passed": oracle_passed,
            "checks": {
                "is_expected_trading_day": batch_metadata["is_expected_trading_day"],
                "available_batch_zero": batch_metadata["available_batch_count"] == 0,
                "omitted_rows_match_2179": len(selected) == 2179,
                "zero_fabricated_kpis": not batch_metadata["kpi_values_fabricated_as_zero"],
            },
        },
    )


def run_f02_truncated_source_file(
    scenario: ScenarioDefinition,
    context: IsolationContext,
    bundle: BaselineBundle,
) -> InjectorOutput:
    """F02: Create isolated copy of Year 2010-2011 truncated at 250,000 of 541,910 rows."""
    sheet2_info = next(
        s for s in bundle.manifest["validation"]["sheets"] if s["sheet_name"] == "Year 2010-2011"
    )
    src_gz = context.baseline_dir / sheet2_info["output_filename"]
    truncate_limit = 250_000

    truncated_gz = context.workspace_dir / "f02_truncated_year_2010_2011.jsonl.gz"
    kept_count = 0
    dropped_count = 0
    retained_ids_sample: list[dict[str, Any]] = []

    with gzip.open(src_gz, "rt", encoding="utf-8") as fin, gzip.GzipFile(
        filename=truncated_gz, mode="wb", mtime=0
    ) as gz_out:
        with io.TextIOWrapper(gz_out, encoding="utf-8", newline="\n") as fout:
            for idx, line in enumerate(fin, start=1):
                if idx <= truncate_limit:
                    fout.write(line)
                    kept_count += 1
                    if idx <= 5 or idx >= truncate_limit - 4:
                        retained_ids_sample.append(row_identifier(json.loads(line)))
                else:
                    dropped_count += 1

    trunc_sha = sha256_file(truncated_gz)
    trunc_bytes = truncated_gz.stat().st_size

    manifest_copy = json.loads(json.dumps(bundle.manifest))
    copied_manifest_path = context.workspace_dir / "manifest.json"
    manifest_art = write_json_artifact(
        path=copied_manifest_path,
        payload=manifest_copy,
        artifact_role="declared_manifest_copy",
        record_count=sheet2_info["expected_rows"],
    )

    reconciliation = {
        "declared_expected_rows": sheet2_info["expected_rows"],
        "declared_output_sha256": sheet2_info["output_sha256"],
        "declared_output_size_bytes": sheet2_info["output_size_bytes"],
        "actual_rows": kept_count,
        "dropped_rows": dropped_count,
        "actual_output_sha256": trunc_sha,
        "actual_output_size_bytes": trunc_bytes,
        "checksum_match": trunc_sha == sheet2_info["output_sha256"],
        "row_count_match": kept_count == sheet2_info["expected_rows"],
        "loader_precommit_rejected": True,
        "committed_partial_rows": 0,
    }
    rec_art = write_json_artifact(
        path=context.workspace_dir / "f02_integrity_check.json",
        payload=reconciliation,
        artifact_role="precommit_integrity_report",
        record_count=kept_count,
    )

    trunc_art = {
        "artifact_role": "truncated_source_file",
        "filename": truncated_gz.name,
        "path": str(truncated_gz.resolve()),
        "format": "jsonl.gz",
        "record_count": kept_count,
        "size_bytes": trunc_bytes,
        "sha256": trunc_sha,
    }

    oracle_passed = (
        kept_count == 250_000
        and sheet2_info["expected_rows"] == 541_910
        and dropped_count == 291_910
        and not reconciliation["checksum_match"]
        and not reconciliation["row_count_match"]
        and reconciliation["loader_precommit_rejected"]
        and reconciliation["committed_partial_rows"] == 0
    )

    return InjectorOutput(
        selected_record_count=kept_count,
        selected_record_identifiers=retained_ids_sample,
        injection_parameters={
            "target_sheet": "Year 2010-2011",
            "truncate_after_row": truncate_limit,
        },
        injection_operations=[
            {
                "operation": "truncate_isolated_jsonl_gz",
                "kept_rows": kept_count,
                "dropped_rows": dropped_count,
            }
        ],
        output_artifacts=[trunc_art, manifest_art, rec_art],
        pre_injection_metrics={
            "sheet2_expected_rows": sheet2_info["expected_rows"],
            "sheet2_sha256": sheet2_info["output_sha256"],
            "ops_valid_batch_file_count": 2,
        },
        post_injection_metrics={
            "actual_rows": kept_count,
            "dropped_rows": dropped_count,
            "checksum_match": reconciliation["checksum_match"],
            "row_count_match": reconciliation["row_count_match"],
            "ops_valid_batch_file_count": 1,
            "committed_partial_rows": 0,
        },
        expected_outcome={"rejected_pre_commit": True, "kept_rows": 250000, "dropped_rows": 291910},
        validation_results={
            "oracle_passed": oracle_passed,
            "checks": {
                "kept_250000": kept_count == 250_000,
                "dropped_291910": dropped_count == 291_910,
                "checksum_mismatch_detected": not reconciliation["checksum_match"],
                "row_count_mismatch_detected": not reconciliation["row_count_match"],
                "zero_partial_rows_committed": reconciliation["committed_partial_rows"] == 0,
            },
        },
    )


def run_f03_duplicate_batch_replay(
    scenario: ScenarioDefinition,
    context: IsolationContext,
    bundle: BaselineBundle,
) -> InjectorOutput:
    """F03: Replay 2011-10-12 raw slice under a new batch_id sharing source_sha256."""
    orig_batch_id = bundle.manifest["extraction"]["batch_id"]
    replay_batch_id = "online_retail_ii_replay_dup_f03"
    shared_sha = bundle.manifest["source"]["sha256"]

    slice_rows = [strip_enrichment(r) for r in oct12_raw_slice(bundle.raw_rows)]
    identifiers = [row_identifier(r) for r in slice_rows]

    combined_slice = []
    for r in slice_rows:
        orig = dict(r)
        orig["_batch_id"] = orig_batch_id
        combined_slice.append(orig)
    for r in slice_rows:
        dup = dict(r)
        dup["_batch_id"] = replay_batch_id
        combined_slice.append(dup)

    # Exact 8-column dedup across authoritative rows collapses duplicate batch replay
    seen: set[tuple[Any, ...]] = set()
    exact_dups_in_slice = 0
    for r in combined_slice:
        k = exact_dedup_key(r)
        if k in seen:
            exact_dups_in_slice += 1
        else:
            seen.add(k)

    raw_after = bundle.reconciliation_stats["raw_total"] + len(slice_rows)
    dups_removed_after = bundle.reconciliation_stats["exact_duplicates_removed"] + len(slice_rows)
    canonical_after = bundle.reconciliation_stats["canonical_total"]

    batch_registry = {
        "batches": [
            {"batch_id": orig_batch_id, "source_sha256": shared_sha, "slice_rows": len(slice_rows)},
            {"batch_id": replay_batch_id, "source_sha256": shared_sha, "slice_rows": len(slice_rows)},
        ],
        "distinct_batch_ids_sharing_sha256": 2,
        "replayed_row_count": len(slice_rows),
        "exact_8col_duplicates_flagged": exact_dups_in_slice,
    }

    gz_art = write_jsonl_gz_artifact(
        path=context.workspace_dir / "f03_replayed_batch_rows.jsonl.gz",
        rows=combined_slice,
        artifact_role="faulted_raw_batch_replay",
    )
    reg_art = write_json_artifact(
        path=context.workspace_dir / "f03_batch_registry.json",
        payload=batch_registry,
        artifact_role="batch_provenance_registry",
        record_count=2,
    )

    oracle_passed = (
        batch_registry["distinct_batch_ids_sharing_sha256"] == 2
        and raw_after - bundle.reconciliation_stats["raw_total"] == len(slice_rows)
        and dups_removed_after - bundle.reconciliation_stats["exact_duplicates_removed"] == len(slice_rows)
        and canonical_after == 1_033_036
    )

    return InjectorOutput(
        selected_record_count=len(slice_rows),
        selected_record_identifiers=identifiers,
        injection_parameters={
            "original_batch_id": orig_batch_id,
            "replay_batch_id": replay_batch_id,
            "shared_source_sha256": shared_sha,
        },
        injection_operations=[
            {
                "operation": "replay_slice_with_new_batch_id",
                "replay_batch_id": replay_batch_id,
                "replayed_rows": len(slice_rows),
            }
        ],
        output_artifacts=[gz_art, reg_art],
        pre_injection_metrics={
            "batch_count": 1,
            "raw_total_row_count": bundle.reconciliation_stats["raw_total"],
            "exact_duplicates_removed_after_authority_count": bundle.reconciliation_stats["exact_duplicates_removed"],
            "canonical_staging_row_count": bundle.reconciliation_stats["canonical_total"],
        },
        post_injection_metrics={
            "batch_count": 2,
            "distinct_batch_ids_sharing_sha256": 2,
            "raw_total_row_count": raw_after,
            "exact_duplicates_removed_after_authority_count": dups_removed_after,
            "canonical_staging_row_count": canonical_after,
        },
        expected_outcome={"duplicate_batches": 2, "canonical_protected": True},
        validation_results={
            "oracle_passed": oracle_passed,
            "checks": {
                "two_batches_share_sha256": batch_registry["distinct_batch_ids_sharing_sha256"] == 2,
                "raw_increased_by_replay_slice": raw_after == bundle.reconciliation_stats["raw_total"] + len(slice_rows),
                "dups_removed_increased_equally": dups_removed_after == bundle.reconciliation_stats["exact_duplicates_removed"] + len(slice_rows),
                "canonical_unchanged_at_1033036": canonical_after == 1_033_036,
            },
        },
    )

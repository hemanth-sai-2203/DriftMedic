"""Bounded LangGraph state machine for DriftMedic incident investigation."""

from __future__ import annotations

import time
import uuid
from typing import Any

from langgraph.graph import END, START, StateGraph

from analytics.investigation.checkpoints import build_thread_config, open_checkpointer
from analytics.investigation.config import InvestigationConfig, get_investigation_config
from analytics.investigation.gemini_client import (
    GoogleGenAIAssistant,
    InvestigationAssistant,
    build_deterministic_fallback_narrative,
    validate_narrative_citations,
)
from analytics.investigation.models import (
    InvestigationResult,
    InvestigationState,
    InvestigationStatus,
    ToolCallRecord,
)
from analytics.investigation.tool_registry import InvestigationToolkit
from analytics.observability.logging import redact_string


def _tick_and_check_bounds(state: InvestigationState) -> str | None:
    """Return an error reason if iteration or duration bounds are exceeded."""
    iterations = int(state.get("iteration_count", 0)) + 1
    max_iter = int(state.get("max_iterations", 10))
    if iterations > max_iter:
        return f"Exceeded max_iterations ({max_iter})."
    started = float(state.get("started_at_monotonic", 0.0))
    max_dur = float(state.get("max_duration_seconds", 60.0))
    if started > 0 and (time.monotonic() - started) > max_dur:
        return f"Exceeded max_duration_seconds ({max_dur})."
    return None


def build_investigation_graph(
    *,
    toolkit: InvestigationToolkit,
    assistant: InvestigationAssistant,
    checkpointer: Any = None,
    interrupt_before: list[str] | None = None,
):
    """Compile the bounded LangGraph investigation state machine."""

    def load_incident(state: InvestigationState) -> dict[str, Any]:
        err = _tick_and_check_bounds(state)
        if err:
            return {"status": InvestigationStatus.FAILED.value, "error_message": err, "current_step": "load_incident"}

        calls = list(state.get("tool_calls", []))
        max_calls = int(state.get("max_tool_calls", 12))
        inc_id = state["incident_id"]

        inc, rec_inc = toolkit.dispatch(
            "get_incident",
            {"incident_id": inc_id},
            existing_calls=calls,
            max_tool_calls=max_calls,
        )
        calls.append(rec_inc.to_dict())
        if rec_inc.status != "OK" or inc is None:
            return {
                "current_step": "load_incident",
                "iteration_count": int(state.get("iteration_count", 0)) + 1,
                "tool_calls": calls,
                "status": InvestigationStatus.FAILED.value,
                "error_message": rec_inc.error_message or "Failed to load incident.",
            }

        ev_list, rec_ev = toolkit.dispatch(
            "list_incident_evidence",
            {"incident_id": inc_id},
            existing_calls=calls,
            max_tool_calls=max_calls,
        )
        calls.append(rec_ev.to_dict())
        evidence_items = ev_list if (rec_ev.status == "OK" and isinstance(ev_list, list)) else []
        valid_ids = sorted(
            {
                str(x)
                for item in evidence_items
                for x in (item.get("id"), item.get("reference_id"), item.get("evidence_key"))
                if x
            }
        )
        return {
            "current_step": "load_incident",
            "iteration_count": int(state.get("iteration_count", 0)) + 1,
            "incident": inc,
            "evidence_items": evidence_items,
            "valid_evidence_ids": valid_ids,
            "tool_calls": calls,
            "status": InvestigationStatus.RUNNING.value,
        }

    def assess_evidence(state: InvestigationState) -> dict[str, Any]:
        err = _tick_and_check_bounds(state)
        if err:
            return {"status": InvestigationStatus.FAILED.value, "error_message": err, "current_step": "assess_evidence"}

        evidence_items = state.get("evidence_items", [])
        sources = {item.get("evidence_source") for item in evidence_items}
        missing: list[str] = []
        if not evidence_items:
            missing.append("No evidence items are attached to this incident.")
        else:
            if "phase11_dq" not in sources:
                missing.append("No Phase 11 deterministic DQ evidence attached.")
            if "phase12_anomaly" not in sources:
                missing.append("No Phase 12 statistical anomaly evidence attached.")
        return {
            "current_step": "assess_evidence",
            "iteration_count": int(state.get("iteration_count", 0)) + 1,
            "missing_info": missing,
        }

    def gather_lineage(state: InvestigationState) -> dict[str, Any]:
        err = _tick_and_check_bounds(state)
        if err:
            return {"status": InvestigationStatus.FAILED.value, "error_message": err, "current_step": "gather_lineage"}

        calls = list(state.get("tool_calls", []))
        max_calls = int(state.get("max_tool_calls", 12))
        lineage_summary: dict[str, Any] | None = None
        blast_reports: list[dict[str, Any]] = []

        if state.get("include_dbt_lineage", True):
            res, rec = toolkit.dispatch(
                "build_dbt_lineage_summary",
                {},
                existing_calls=calls,
                max_tool_calls=max_calls,
            )
            calls.append(rec.to_dict())
            if rec.status == "OK":
                lineage_summary = res

            seen_cols: set[tuple[str, str]] = set()
            for ev in state.get("evidence_items", []):
                rel = ev.get("relation_name")
                col = ev.get("column_name")
                if rel and col and (rel, col) not in seen_cols:
                    seen_cols.add((rel, col))
                    br, br_rec = toolkit.dispatch(
                        "calculate_column_blast_radius",
                        {"relation_name": rel, "column_name": col},
                        existing_calls=calls,
                        max_tool_calls=max_calls,
                    )
                    calls.append(br_rec.to_dict())
                    if br_rec.status == "OK" and isinstance(br, dict):
                        blast_reports.append(br)
                    if len(seen_cols) >= 3:
                        break

        return {
            "current_step": "gather_lineage",
            "iteration_count": int(state.get("iteration_count", 0)) + 1,
            "lineage_summary": lineage_summary,
            "blast_radius_reports": blast_reports,
            "tool_calls": calls,
        }

    def run_rca(state: InvestigationState) -> dict[str, Any]:
        err = _tick_and_check_bounds(state)
        if err:
            return {"status": InvestigationStatus.FAILED.value, "error_message": err, "current_step": "run_rca"}

        calls = list(state.get("tool_calls", []))
        max_calls = int(state.get("max_tool_calls", 12))
        analysis, rec = toolkit.dispatch(
            "run_deterministic_rca",
            {
                "incident_id": state["incident_id"],
                "include_dbt_lineage": bool(state.get("include_dbt_lineage", True)),
                "actor": state.get("actor", "investigation_agent"),
            },
            existing_calls=calls,
            max_tool_calls=max_calls,
        )
        calls.append(rec.to_dict())

        valid_ids = set(state.get("valid_evidence_ids", []))
        rca_report: dict[str, Any] | None = None
        analysis_id: str | None = None
        if rec.status == "OK" and isinstance(analysis, dict):
            analysis_id = analysis.get("id")
            rca_report = analysis.get("report_json") or {}
            for eid in analysis.get("evidence_ids") or []:
                valid_ids.add(str(eid))
            if analysis_id:
                valid_ids.add(str(analysis_id))
            leading = rca_report.get("leading_candidate") or {}
            if leading.get("candidate_id"):
                valid_ids.add(str(leading["candidate_id"]))

        return {
            "current_step": "run_rca",
            "iteration_count": int(state.get("iteration_count", 0)) + 1,
            "tool_calls": calls,
            "analysis_id": analysis_id,
            "rca_report": rca_report,
            "valid_evidence_ids": sorted(valid_ids),
            "status": (
                InvestigationStatus.FAILED.value
                if rec.status != "OK"
                else state.get("status", InvestigationStatus.RUNNING.value)
            ),
            "error_message": (
                redact_string(rec.error_message or "Deterministic RCA failed.")
                if rec.status != "OK"
                else state.get("error_message")
            ),
        }

    def generate_narrative(state: InvestigationState) -> dict[str, Any]:
        err = _tick_and_check_bounds(state)
        if err:
            return {"status": InvestigationStatus.FAILED.value, "error_message": err, "current_step": "generate_narrative"}

        incident = state.get("incident") or {}
        evidence_items = state.get("evidence_items", [])
        rca_report = state.get("rca_report")
        valid_ids = state.get("valid_evidence_ids", [])
        missing = state.get("missing_info", [])

        try:
            draft = assistant.generate_narrative(
                incident=incident,
                evidence_items=evidence_items,
                rca_report=rca_report,
                valid_evidence_ids=valid_ids,
                missing_info=missing,
            )
        except Exception as exc:
            draft = build_deterministic_fallback_narrative(
                incident=incident,
                rca_report=rca_report,
                valid_evidence_ids=valid_ids,
                missing_info=missing,
                reason=f"Assistant error handled gracefully: {redact_string(str(exc))}",
            )

        return {
            "current_step": "generate_narrative",
            "iteration_count": int(state.get("iteration_count", 0)) + 1,
            "narrative": draft.summary,
            "cited_evidence_ids": list(draft.cited_evidence_ids),
            "unresolved_questions": list(draft.unresolved_questions),
        }

    def validate_narrative(state: InvestigationState) -> dict[str, Any]:
        err = _tick_and_check_bounds(state)
        if err:
            return {"status": InvestigationStatus.FAILED.value, "error_message": err, "current_step": "validate_narrative"}

        from analytics.investigation.models import NarrativeResponse

        draft = NarrativeResponse(
            summary=state.get("narrative", ""),
            cited_evidence_ids=list(state.get("cited_evidence_ids", [])),
            unresolved_questions=list(state.get("unresolved_questions", [])),
        )
        verified, invalid = validate_narrative_citations(
            draft, state.get("valid_evidence_ids", [])
        )
        unresolved = list(draft.unresolved_questions)
        if invalid:
            unresolved.append(
                f"Removed unsupported citation ID(s) not present in evidence: {', '.join(invalid)}."
            )
        return {
            "current_step": "validate_narrative",
            "iteration_count": int(state.get("iteration_count", 0)) + 1,
            "cited_evidence_ids": verified,
            "invalid_citations": invalid,
            "unresolved_questions": unresolved,
        }

    def finalize(state: InvestigationState) -> dict[str, Any]:
        rca_report = state.get("rca_report") or {}
        leading = rca_report.get("leading_candidate")
        evidence_items = state.get("evidence_items", [])
        if state.get("status") == InvestigationStatus.FAILED.value:
            final_status = InvestigationStatus.FAILED.value
        elif not evidence_items or not leading:
            final_status = InvestigationStatus.INCONCLUSIVE.value
        else:
            final_status = InvestigationStatus.COMPLETED.value

        return {
            "current_step": "finalize",
            "iteration_count": int(state.get("iteration_count", 0)) + 1,
            "status": final_status,
        }

    def _route_after_load(state: InvestigationState) -> str:
        if state.get("status") == InvestigationStatus.FAILED.value:
            return END
        return "assess_evidence"

    def _route_after_assess(state: InvestigationState) -> str:
        if state.get("status") == InvestigationStatus.FAILED.value:
            return "finalize"
        if not state.get("evidence_items"):
            return "generate_narrative"
        return "gather_lineage"

    graph = StateGraph(InvestigationState)
    graph.add_node("load_incident", load_incident)
    graph.add_node("assess_evidence", assess_evidence)
    graph.add_node("gather_lineage", gather_lineage)
    graph.add_node("run_rca", run_rca)
    graph.add_node("generate_narrative", generate_narrative)
    graph.add_node("validate_narrative", validate_narrative)
    graph.add_node("finalize", finalize)

    graph.add_edge(START, "load_incident")
    graph.add_conditional_edges("load_incident", _route_after_load, {"assess_evidence": "assess_evidence", END: END})
    graph.add_conditional_edges(
        "assess_evidence",
        _route_after_assess,
        {"gather_lineage": "gather_lineage", "generate_narrative": "generate_narrative", "finalize": "finalize"},
    )
    graph.add_edge("gather_lineage", "run_rca")
    graph.add_edge("run_rca", "generate_narrative")
    graph.add_edge("generate_narrative", "validate_narrative")
    graph.add_edge("validate_narrative", "finalize")
    graph.add_edge("finalize", END)

    return graph.compile(checkpointer=checkpointer, interrupt_before=interrupt_before or [])


def _state_to_result(
    *,
    thread_id: str,
    incident_id: str,
    state: dict[str, Any],
    checkpoint_backend: str,
    interrupted: bool = False,
) -> InvestigationResult:
    rca_report = state.get("rca_report") or {}
    leading = rca_report.get("leading_candidate") or {}
    raw_status = InvestigationStatus.INTERRUPTED.value if interrupted else state.get("status", InvestigationStatus.FAILED.value)
    return InvestigationResult(
        thread_id=thread_id,
        incident_id=incident_id,
        status=InvestigationStatus(raw_status),
        analysis_id=state.get("analysis_id"),
        analysis_status=rca_report.get("analysis_status"),
        leading_candidate_id=leading.get("candidate_id"),
        narrative=state.get("narrative", ""),
        cited_evidence_ids=list(state.get("cited_evidence_ids", [])),
        invalid_citations=list(state.get("invalid_citations", [])),
        unresolved_questions=list(state.get("unresolved_questions", [])),
        tool_calls=[ToolCallRecord(**tc) for tc in state.get("tool_calls", [])],
        iteration_count=int(state.get("iteration_count", 0)),
        checkpoint_backend=checkpoint_backend,
        error_message=state.get("error_message"),
    )


def run_investigation(
    *,
    incident_id: str,
    toolkit: InvestigationToolkit,
    assistant: InvestigationAssistant | None = None,
    config: InvestigationConfig | None = None,
    include_dbt_lineage: bool = True,
    actor: str = "investigation_agent",
    thread_id: str | None = None,
    checkpointer: Any = None,
    checkpoint_backend: str = "memory",
    interrupt_before: list[str] | None = None,
    resume: bool = False,
) -> InvestigationResult:
    """Execute or resume a bounded LangGraph investigation."""
    cfg = config or get_investigation_config()
    tid = thread_id or str(uuid.uuid4())
    llm = assistant or GoogleGenAIAssistant(cfg)
    thread_cfg = build_thread_config(tid)

    def _execute(cp: Any, backend_name: str) -> InvestigationResult:
        compiled = build_investigation_graph(
            toolkit=toolkit,
            assistant=llm,
            checkpointer=cp,
            interrupt_before=interrupt_before,
        )
        if resume:
            compiled.invoke(None, config=thread_cfg)
        else:
            initial_state: InvestigationState = {
                "thread_id": tid,
                "incident_id": incident_id,
                "include_dbt_lineage": include_dbt_lineage,
                "actor": actor,
                "max_iterations": cfg.max_iterations,
                "max_tool_calls": cfg.max_tool_calls,
                "max_duration_seconds": cfg.max_duration_seconds,
                "started_at_monotonic": time.monotonic(),
                "iteration_count": 0,
                "tool_calls": [],
                "evidence_items": [],
                "valid_evidence_ids": [],
                "missing_info": [],
                "cited_evidence_ids": [],
                "invalid_citations": [],
                "unresolved_questions": [],
            }
            compiled.invoke(initial_state, config=thread_cfg)

        snapshot = compiled.get_state(thread_cfg)
        interrupted = bool(snapshot.next)
        return _state_to_result(
            thread_id=tid,
            incident_id=incident_id,
            state=dict(snapshot.values),
            checkpoint_backend=backend_name,
            interrupted=interrupted,
        )

    if checkpointer is not None:
        return _execute(checkpointer, checkpoint_backend)

    with open_checkpointer(
        database_url=cfg.checkpoint_database_url,
        prefer_postgres=bool(cfg.checkpoint_database_url),
    ) as (cp, backend_name):
        return _execute(cp, backend_name)

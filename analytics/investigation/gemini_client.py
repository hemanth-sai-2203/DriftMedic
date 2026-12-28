"""Bounded Gemini API integration for evidence-grounded investigation narratives."""

from __future__ import annotations

import json
import time
from typing import Any, Protocol

from analytics.investigation.config import InvestigationConfig
from analytics.investigation.models import NarrativeResponse
from analytics.observability.logging import redact_string

SYSTEM_INSTRUCTION = (
    "You are DriftMedic's bounded investigation assistant. "
    "You must ONLY summarize supplied incident evidence and the authoritative Phase 14 "
    "deterministic RCA report. "
    "NEVER fabricate evidence IDs, invent root causes, alter deterministic ranking scores, "
    "generate remediation patches, or suggest executing SQL/dbt directly. "
    "Return strict JSON with keys: "
    '{"summary": str, "cited_evidence_ids": [str], "unresolved_questions": [str]}.'
)


class InvestigationAssistant(Protocol):
    def generate_narrative(
        self,
        *,
        incident: dict[str, Any],
        evidence_items: list[dict[str, Any]],
        rca_report: dict[str, Any] | None,
        valid_evidence_ids: list[str],
        missing_info: list[str],
    ) -> NarrativeResponse: ...


def build_deterministic_fallback_narrative(
    *,
    incident: dict[str, Any],
    rca_report: dict[str, Any] | None,
    valid_evidence_ids: list[str],
    missing_info: list[str],
    reason: str | None = None,
) -> NarrativeResponse:
    """Evidence-referenced narrative used offline or when Gemini is unavailable."""
    title = incident.get("title", "Unknown incident")
    if not rca_report:
        summary = f"Investigation for '{title}' could not complete deterministic RCA."
        if reason:
            summary += f" Reason: {reason}."
        return NarrativeResponse(
            summary=summary,
            cited_evidence_ids=[],
            unresolved_questions=list(missing_info) or ["Attach Phase 11 DQ or Phase 12 anomaly evidence."],
            provider="deterministic_fallback",
            model="none",
        )

    status = rca_report.get("analysis_status", "UNKNOWN")
    leading = rca_report.get("leading_candidate") or {}
    leading_id = leading.get("candidate_id")
    leading_label = leading.get("label") or leading_id or "none"
    svt = rca_report.get("source_vs_transformation", "UNKNOWN")
    confidence = rca_report.get("overall_confidence", "LOW")

    parts = [
        f"Incident '{title}' was evaluated by the authoritative Phase 14 deterministic RCA engine "
        f"(status={status}, source_vs_transformation={svt}, confidence={confidence})."
    ]
    if leading_id:
        score = leading.get("score")
        parts.append(f"Leading deterministic candidate: {leading_label} (score={score}).")
    else:
        parts.append("No leading root-cause candidate could be established from current evidence.")

    if valid_evidence_ids:
        parts.append(f"Referenced evidence IDs: {', '.join(valid_evidence_ids[:10])}.")
    if reason:
        parts.append(f"Assistant note: {reason}.")

    unresolved = list(missing_info)
    if not leading_id:
        unresolved.append("Additional upstream DQ or anomaly evidence is required to rank a cause.")

    return NarrativeResponse(
        summary=" ".join(parts),
        cited_evidence_ids=list(valid_evidence_ids[:20]),
        unresolved_questions=unresolved,
        provider="deterministic_fallback",
        model="none",
    )


class DeterministicFakeAssistant:
    """Deterministic fake assistant for offline tests (zero network calls)."""

    def __init__(
        self,
        *,
        summary: str | None = None,
        cited_evidence_ids: list[str] | None = None,
        unresolved_questions: list[str] | None = None,
        raise_error: Exception | None = None,
    ) -> None:
        self._summary = summary
        self._cited = cited_evidence_ids
        self._unresolved = unresolved_questions
        self._raise_error = raise_error

    def generate_narrative(
        self,
        *,
        incident: dict[str, Any],
        evidence_items: list[dict[str, Any]],
        rca_report: dict[str, Any] | None,
        valid_evidence_ids: list[str],
        missing_info: list[str],
    ) -> NarrativeResponse:
        if self._raise_error is not None:
            raise self._raise_error
        if self._summary is not None:
            return NarrativeResponse(
                summary=self._summary,
                cited_evidence_ids=list(
                    self._cited if self._cited is not None else valid_evidence_ids
                ),
                unresolved_questions=list(
                    self._unresolved if self._unresolved is not None else missing_info
                ),
                provider="fake_gemini",
                model="fake-gemini-model",
            )
        base = build_deterministic_fallback_narrative(
            incident=incident,
            rca_report=rca_report,
            valid_evidence_ids=valid_evidence_ids,
            missing_info=missing_info,
        )
        return NarrativeResponse(
            summary=base.summary,
            cited_evidence_ids=base.cited_evidence_ids,
            unresolved_questions=base.unresolved_questions,
            provider="fake_gemini",
            model="fake-gemini-model",
        )


class GoogleGenAIAssistant:
    """Production Gemini assistant using the installed `google.genai` SDK."""

    def __init__(self, config: InvestigationConfig) -> None:
        self._config = config

    def generate_narrative(
        self,
        *,
        incident: dict[str, Any],
        evidence_items: list[dict[str, Any]],
        rca_report: dict[str, Any] | None,
        valid_evidence_ids: list[str],
        missing_info: list[str],
    ) -> NarrativeResponse:
        if not self._config.has_gemini_key():
            return build_deterministic_fallback_narrative(
                incident=incident,
                rca_report=rca_report,
                valid_evidence_ids=valid_evidence_ids,
                missing_info=missing_info,
                reason="GEMINI_API_KEY not configured",
            )

        from google import genai
        from google.genai import types

        client = genai.Client(api_key=self._config.gemini_api_key)
        prompt_payload = {
            "incident": {
                "id": incident.get("id"),
                "title": incident.get("title"),
                "severity": incident.get("severity"),
                "source_pipeline": incident.get("source_pipeline"),
            },
            "valid_evidence_ids": valid_evidence_ids,
            "missing_info": missing_info,
            "evidence_count": len(evidence_items),
            "rca_report_summary": {
                "analysis_status": (rca_report or {}).get("analysis_status"),
                "source_vs_transformation": (rca_report or {}).get("source_vs_transformation"),
                "overall_confidence": (rca_report or {}).get("overall_confidence"),
                "leading_candidate": (rca_report or {}).get("leading_candidate"),
            },
        }
        prompt = (
            "Summarize this investigation using ONLY the provided facts and valid_evidence_ids.\n"
            + json.dumps(prompt_payload, default=str)
        )

        last_exc: Exception | None = None
        attempts = max(1, self._config.gemini_max_retries + 1)
        for attempt in range(attempts):
            try:
                response = client.models.generate_content(
                    model=self._config.gemini_model,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        system_instruction=SYSTEM_INSTRUCTION,
                        max_output_tokens=self._config.gemini_max_output_tokens,
                        temperature=0.0,
                        response_mime_type="application/json",
                        http_options=types.HttpOptions(
                            timeout=int(self._config.gemini_timeout_seconds * 1000)
                        ),
                    ),
                )
                parsed = json.loads(response.text or "{}")
                return NarrativeResponse(
                    summary=str(parsed.get("summary", "")).strip(),
                    cited_evidence_ids=[str(x) for x in parsed.get("cited_evidence_ids", [])],
                    unresolved_questions=[str(x) for x in parsed.get("unresolved_questions", [])],
                    provider="google_genai",
                    model=self._config.gemini_model,
                )
            except Exception as exc:
                last_exc = exc
                if attempt + 1 < attempts:
                    time.sleep(0.25 * (attempt + 1))

        raise RuntimeError(
            f"Gemini request failed after {attempts} attempt(s): {redact_string(str(last_exc))}"
        ) from None


def validate_narrative_citations(
    narrative: NarrativeResponse,
    valid_evidence_ids: list[str],
) -> tuple[list[str], list[str]]:
    """Separate verified citations from unsupported/fabricated citation IDs."""
    valid_set = set(valid_evidence_ids)
    verified: list[str] = []
    invalid: list[str] = []
    for cid in narrative.cited_evidence_ids:
        if cid in valid_set:
            if cid not in verified:
                verified.append(cid)
        elif cid not in invalid:
            invalid.append(cid)
    return verified, invalid

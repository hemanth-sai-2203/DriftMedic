"""Safe public Interactive Lab endpoints (strictly allowlisted, ephemeral, stateless).

All routes require BOTH:
  - PUBLIC_DEMO_MODE=true
  - PUBLIC_INTERACTIVE_LAB_ENABLED=true
"""

from __future__ import annotations

from pathlib import Path, PurePosixPath

from fastapi import APIRouter, HTTPException, Request, status

from analytics.branch_remediation.models import PatchFileChange
from analytics.branch_remediation.patch_validator import validate_candidate_patch
from analytics.observability.metrics import DEFAULT_METRICS
from backend.app.api.routes import _load_lineage_or_404
from backend.app.core.config import get_settings
from backend.app.core.demo_limits import (
    DEMO_RUN_ID_PATTERN,
    LAB_CONCURRENCY_SEMAPHORE,
    LAB_RATE_LIMITER,
    LAB_RUN_CACHE,
    MAX_PATCH_REQUEST_BYTES,
    MAX_RUN_REQUEST_BYTES,
)
from backend.app.schemas.demo import (
    DemoPatchValidateRequest,
    DemoPatchValidateResponse,
    DemoRunRequest,
    DemoRunResult,
    DemoScenarioInfo,
)
from backend.app.services.demo_service import (
    DemoRunService,
    UnsupportedScenarioError,
    list_allowed_demo_scenarios,
)

demo_router = APIRouter(prefix="/demo", tags=["interactive-lab"])

REPO_ROOT = Path(__file__).resolve().parents[3]
_ALLOWED_MODEL_ROOT = (REPO_ROOT / "analytics" / "dbt" / "models").resolve()


def _require_lab_enabled() -> None:
    settings = get_settings()
    if not (settings.public_demo_mode and settings.public_interactive_lab_enabled):
        DEFAULT_METRICS.safety_blocks_total.labels(reason="interactive_lab_disabled").inc()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Public Interactive Lab is disabled.",
        )


def _client_key(request: Request) -> str:
    # Do NOT blindly trust user-supplied X-Forwarded-For headers.
    return request.client.host if request.client and request.client.host else "unknown"


async def _enforce_body_size(request: Request, max_bytes: int) -> None:
    cl_header = request.headers.get("content-length")
    if cl_header is not None:
        try:
            if int(cl_header) > max_bytes:
                DEFAULT_METRICS.safety_blocks_total.labels(reason="lab_payload_too_large").inc()
                raise HTTPException(
                    status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                    detail=f"Request body exceeds maximum allowed size ({max_bytes} bytes).",
                )
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid Content-Length header.",
            ) from None
    raw = await request.body()
    if len(raw) > max_bytes:
        DEFAULT_METRICS.safety_blocks_total.labels(reason="lab_payload_too_large").inc()
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"Request body exceeds maximum allowed size ({max_bytes} bytes).",
        )


def _enforce_rate_limit(request: Request) -> None:
    if not LAB_RATE_LIMITER.allow(_client_key(request)):
        DEFAULT_METRICS.safety_blocks_total.labels(reason="lab_rate_limited").inc()
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Interactive Lab rate limit exceeded. Please retry shortly.",
        )


@demo_router.get("/scenarios", response_model=list[DemoScenarioInfo])
def get_demo_scenarios() -> list[DemoScenarioInfo]:
    _require_lab_enabled()
    return list_allowed_demo_scenarios()


@demo_router.post("/runs", response_model=DemoRunResult, status_code=status.HTTP_201_CREATED)
async def create_demo_run(request: Request, payload: DemoRunRequest) -> DemoRunResult:
    _require_lab_enabled()
    await _enforce_body_size(request, MAX_RUN_REQUEST_BYTES)
    _enforce_rate_limit(request)

    if not LAB_CONCURRENCY_SEMAPHORE.acquire(blocking=False):
        DEFAULT_METRICS.safety_blocks_total.labels(reason="lab_concurrency_limit").inc()
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Interactive Lab is busy executing another scenario. Please retry shortly.",
        )
    try:
        settings = get_settings()
        lineage_graph = None
        dbt_dir = Path(settings.dbt_project_dir)
        if (dbt_dir / "dbt_project.yml").is_file():
            lineage_graph = _load_lineage_or_404(settings.dbt_project_dir)
        service = DemoRunService()
        result = service.run_scenario(payload.scenario_id, lineage_graph=lineage_graph)
        LAB_RUN_CACHE.put(result.run_id, result.model_dump())
        return result
    except UnsupportedScenarioError as exc:
        DEFAULT_METRICS.safety_blocks_total.labels(reason="lab_invalid_scenario").inc()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from None
    finally:
        LAB_CONCURRENCY_SEMAPHORE.release()


@demo_router.get("/runs/{run_id}", response_model=DemoRunResult)
def get_demo_run(run_id: str) -> DemoRunResult:
    _require_lab_enabled()
    if DEMO_RUN_ID_PATTERN.fullmatch(run_id) is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid demo run_id format.",
        )
    cached = LAB_RUN_CACHE.get(run_id)
    if cached is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Demo run not found or expired from process-local cache.",
        )
    return DemoRunResult(**cached)


@demo_router.post("/validate-patch", response_model=DemoPatchValidateResponse)
async def validate_demo_patch(
    request: Request, payload: DemoPatchValidateRequest
) -> DemoPatchValidateResponse:
    _require_lab_enabled()
    await _enforce_body_size(request, MAX_PATCH_REQUEST_BYTES)
    _enforce_rate_limit(request)

    normalized = payload.relative_path.replace("\\", "/").strip()
    if (
        not normalized
        or normalized.startswith("/")
        or ":" in normalized
        or ".." in PurePosixPath(normalized).parts
        or PurePosixPath(normalized).suffix.lower() != ".sql"
        or not normalized.startswith("analytics/dbt/models/")
    ):
        DEFAULT_METRICS.safety_blocks_total.labels(reason="lab_disallowed_patch_path").inc()
        return DemoPatchValidateResponse(
            valid=False,
            relative_path=payload.relative_path,
            patch_hash=None,
            risk_level="HIGH",
            unified_diff="",
            destructive_findings=[],
            masking_warnings=[],
            errors=["Path must be an allowlisted .sql file under analytics/dbt/models/ with no traversal."],
        )

    candidate_path = (REPO_ROOT / normalized).resolve()
    try:
        candidate_path.relative_to(_ALLOWED_MODEL_ROOT)
    except ValueError:
        DEFAULT_METRICS.safety_blocks_total.labels(reason="lab_disallowed_patch_path").inc()
        return DemoPatchValidateResponse(
            valid=False,
            relative_path=normalized,
            patch_hash=None,
            risk_level="HIGH",
            unified_diff="",
            destructive_findings=[],
            masking_warnings=[],
            errors=["Resolved patch path escapes analytics/dbt/models/."],
        )

    if not candidate_path.is_file():
        return DemoPatchValidateResponse(
            valid=False,
            relative_path=normalized,
            patch_hash=None,
            risk_level="HIGH",
            unified_diff="",
            destructive_findings=[],
            masking_warnings=[],
            errors=[f"Allowlisted dbt model not found: '{normalized}'."],
        )

    original_content = candidate_path.read_text(encoding="utf-8")
    result = validate_candidate_patch(
        [
            PatchFileChange(
                relative_path=normalized,
                original_content=original_content,
                proposed_content=payload.proposed_content,
            )
        ],
        expected_base_commit="public-demo-stateless",
        allow_masking_warnings=False,
    )
    return DemoPatchValidateResponse(
        valid=result.valid,
        relative_path=normalized,
        patch_hash=result.patch_hash,
        risk_level=result.risk_level,
        unified_diff=result.unified_diff,
        destructive_findings=list(result.destructive_findings),
        masking_warnings=list(result.masking_warnings),
        errors=list(result.errors),
    )

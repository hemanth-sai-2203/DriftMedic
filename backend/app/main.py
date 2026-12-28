"""FastAPI application entrypoint for DriftMedic Official Phase 15."""

from __future__ import annotations

import time

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from analytics.observability.logging import (
    configure_structured_logger,
    set_correlation_id,
    validate_correlation_id,
)
from analytics.observability.metrics import DEFAULT_METRICS
from backend.app.api.demo_routes import demo_router
from backend.app.api.remediation_routes import remediation_router
from backend.app.api.routes import health_router, router as api_router
from backend.app.core.config import get_settings
from backend.app.core.demo_limits import is_allowed_lab_request

_MUTATING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def create_app() -> FastAPI:
    settings = get_settings()
    logger = configure_structured_logger(
        "driftmedic.backend",
        service="driftmedic-backend",
        environment=settings.app_env,
    )
    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description=(
            "DriftMedic Incident Management, Deterministic RCA, Lineage, and "
            "Bounded Investigation API. Note: Public demo mode blocks all mutating "
            "HTTP requests; full OIDC/RBAC login middleware is not yet enabled on "
            "public routes."
        ),
    )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception):
        logger.error(
            "Unhandled server exception",
            exc_info=exc,
            extra={"operation": f"{request.method} {request.url.path}", "status": "500"},
        )
        return JSONResponse(
            status_code=500,
            content={"detail": "Internal server error."},
        )

    @app.middleware("http")
    async def observe_requests(request: Request, call_next):
        corr_id = validate_correlation_id(request.headers.get("X-Correlation-ID"))
        set_correlation_id(corr_id)
        started = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception as exc:
            # Handle inside CORSMiddleware so unexpected 500s still carry CORS headers.
            duration_s = time.perf_counter() - started
            route = request.scope.get("route")
            route_label = getattr(route, "path", None) or "unmatched"
            logger.error(
                "Unhandled server exception",
                exc_info=exc,
                extra={"operation": f"{request.method} {request.url.path}", "status": "500"},
            )
            DEFAULT_METRICS.api_requests_total.labels(
                method=request.method,
                route=route_label,
                status_code="500",
            ).inc()
            DEFAULT_METRICS.api_request_duration_seconds.labels(
                method=request.method,
                route=route_label,
            ).observe(duration_s)
            return JSONResponse(
                status_code=500,
                content={"detail": "Internal server error."},
                headers={"X-Correlation-ID": corr_id},
            )
        duration_s = time.perf_counter() - started
        route = request.scope.get("route")
        route_label = getattr(route, "path", None) or "unmatched"
        DEFAULT_METRICS.api_requests_total.labels(
            method=request.method,
            route=route_label,
            status_code=str(response.status_code),
        ).inc()
        DEFAULT_METRICS.api_request_duration_seconds.labels(
            method=request.method,
            route=route_label,
        ).observe(duration_s)
        response.headers["X-Correlation-ID"] = corr_id
        return response

    if settings.public_demo_mode:

        @app.middleware("http")
        async def block_writes_in_public_demo(request: Request, call_next):
            raw_path = request.scope.get("raw_path")
            decoded_raw = raw_path.decode("latin-1") if isinstance(raw_path, (bytes, bytearray)) else request.url.path
            if (
                settings.public_interactive_lab_enabled
                and is_allowed_lab_request(request.method, decoded_raw)
                and is_allowed_lab_request(request.method, request.url.path)
            ):
                return await call_next(request)
            if request.method in _MUTATING_METHODS:
                DEFAULT_METRICS.safety_blocks_total.labels(reason="public_demo_mode").inc()
                return JSONResponse(
                    status_code=403,
                    content={
                        "detail": "Write operations are disabled in public demo mode."
                    },
                )
            return await call_next(request)
    if settings.cors_allowed_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=list(settings.cors_allowed_origins),
            allow_credentials=False,
            allow_methods=["GET", "POST", "PATCH"],
            allow_headers=["Content-Type", "Authorization", "X-Correlation-ID"],
            expose_headers=["X-Correlation-ID"],
        )
    app.include_router(health_router)
    app.include_router(api_router, prefix=settings.api_prefix)
    app.include_router(demo_router, prefix=settings.api_prefix)
    app.include_router(remediation_router, prefix=settings.api_prefix)
    return app


app = create_app()

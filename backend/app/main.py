"""FastAPI application entrypoint for DriftMedic Official Phase 15."""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from backend.app.api.routes import health_router, router as api_router
from backend.app.core.config import get_settings

_MUTATING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description=(
            "DriftMedic Incident Management & Deterministic RCA Backend "
            "(Official Phase 15). Note: Authentication/RBAC middleware is "
            "deferred to Official Phase 18 before public deployment."
        ),
    )

    if settings.public_demo_mode:

        @app.middleware("http")
        async def block_writes_in_public_demo(request: Request, call_next):
            if request.method in _MUTATING_METHODS:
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
        )
    app.include_router(health_router)
    app.include_router(api_router, prefix=settings.api_prefix)
    return app


app = create_app()

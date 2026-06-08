"""FastAPI application factory and module-level app."""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from alatris.core.config import get_settings
from alatris.core.gateway_config import validate_gateway_config
from alatris.core.problems import (
    Problem,
    ProblemException,
    problem_exception_handler,
    problem_response,
)
from alatris.routers import deals as deals_router
from alatris.routers import health as health_router
from alatris.routers import items as items_router
from alatris.routers import query as query_router
from alatris.routers import review as review_router
from alatris.routers import scope as scope_router
from alatris.routers import views as views_router
from alatris.routers import webhooks as webhooks_router


async def http_exception_handler(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
    """Render Starlette/FastAPI HTTPExceptions as RFC 7807 problem+json."""
    detail = exc.detail if isinstance(exc.detail, str) else None
    problem = Problem(
        title=detail or "HTTP error",
        status=exc.status_code,
        detail=detail,
    )
    return problem_response(problem)


async def validation_exception_handler(
    _request: Request, exc: RequestValidationError
) -> JSONResponse:
    """Render request-validation failures as RFC 7807 problem+json (422)."""
    problem = Problem(
        title="Validation error",
        status=422,
        detail=str(exc.errors()),
    )
    return problem_response(problem)


def create_app() -> FastAPI:
    """Build and configure the FastAPI application."""
    settings = get_settings()
    # Fail fast at boot on a misconfigured real-mode gateway (no-op in mock):
    # missing provider key, mock embedding dim, or an empty route model id.
    validate_gateway_config(settings)
    app = FastAPI(title="Alatris API", version="0.1.0")

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # RFC 7807 exception handlers.
    app.add_exception_handler(ProblemException, problem_exception_handler)  # type: ignore[arg-type]
    app.add_exception_handler(StarletteHTTPException, http_exception_handler)  # type: ignore[arg-type]
    app.add_exception_handler(RequestValidationError, validation_exception_handler)  # type: ignore[arg-type]

    app.include_router(health_router.router)
    app.include_router(deals_router.router)
    app.include_router(items_router.router)
    app.include_router(query_router.router)
    app.include_router(review_router.router)
    app.include_router(scope_router.router)
    app.include_router(views_router.router)
    app.include_router(webhooks_router.router)

    return app


app = create_app()

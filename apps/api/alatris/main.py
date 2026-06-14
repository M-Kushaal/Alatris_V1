"""FastAPI application factory and module-level app."""

from __future__ import annotations

import logging
import uuid
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from alatris.connectors.google import router as google_auth_router
from alatris.connectors.msgraph import router as msgraph_auth_router
from alatris.core.config import get_settings
from alatris.core.gateway_config import validate_gateway_config
from alatris.core.obs import configure_logging, init_sentry, request_id_var
from alatris.core.problems import (
    Problem,
    ProblemException,
    problem_exception_handler,
    problem_response,
)
from alatris.core.spend import BudgetExceededError, RateLimitExceeded
from alatris.core.vectors import DimensionMismatchError, verify_embedding_dim
from alatris.routers import admin as admin_router
from alatris.routers import deals as deals_router
from alatris.routers import health as health_router
from alatris.routers import items as items_router
from alatris.routers import query as query_router
from alatris.routers import review as review_router
from alatris.routers import scope as scope_router
from alatris.routers import session as session_router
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


async def spend_limit_handler(_request: Request, exc: Exception) -> JSONResponse:
    """Render a spend-ceiling or rate-limit refusal as RFC 7807 problem+json (429)."""
    title = "Budget exceeded" if isinstance(exc, BudgetExceededError) else "Rate limited"
    return problem_response(Problem(title=title, status=429, detail=str(exc)))


def create_app() -> FastAPI:
    """Build and configure the FastAPI application."""
    configure_logging()
    init_sentry("api")
    settings = get_settings()
    # Fail fast at boot on a misconfigured real-mode gateway (no-op in mock):
    # missing provider key, mock embedding dim, or an empty route model id.
    validate_gateway_config(settings)
    # Dimension guard: a live Qdrant collection whose vector size differs from
    # EMBEDDING_DIM corrupts retrieval, so refuse to boot rather than fail deep in
    # a search. A transient Qdrant outage at boot is not fatal — /readyz gates that.
    try:
        verify_embedding_dim(settings)
    except DimensionMismatchError:
        raise
    except Exception as exc:  # noqa: BLE001 - Qdrant unreachable at boot is non-fatal
        logging.getLogger("alatris").warning(
            "Could not verify Qdrant dimension at startup: %s", exc
        )
    app = FastAPI(title="Alatris API", version="0.1.0")

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def _request_id_middleware(request: Request, call_next: Any) -> Any:
        """Propagate/generate an X-Request-ID and bind it to every log line."""
        request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex
        token = request_id_var.set(request_id)
        try:
            response = await call_next(request)
        finally:
            request_id_var.reset(token)
        response.headers["X-Request-ID"] = request_id
        return response

    # RFC 7807 exception handlers.
    app.add_exception_handler(ProblemException, problem_exception_handler)  # type: ignore[arg-type]
    app.add_exception_handler(StarletteHTTPException, http_exception_handler)  # type: ignore[arg-type]
    app.add_exception_handler(RequestValidationError, validation_exception_handler)  # type: ignore[arg-type]
    app.add_exception_handler(BudgetExceededError, spend_limit_handler)
    app.add_exception_handler(RateLimitExceeded, spend_limit_handler)

    app.include_router(health_router.router)
    app.include_router(admin_router.router)
    app.include_router(deals_router.router)
    app.include_router(items_router.router)
    app.include_router(query_router.router)
    app.include_router(review_router.router)
    app.include_router(scope_router.router)
    app.include_router(views_router.router)
    app.include_router(webhooks_router.router)
    app.include_router(google_auth_router.router)
    app.include_router(msgraph_auth_router.router)
    app.include_router(session_router.router)

    return app


app = create_app()

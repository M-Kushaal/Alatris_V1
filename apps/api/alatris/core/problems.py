"""RFC 7807 problem-details helpers.

Provides the :class:`Problem` pydantic model, a :class:`ProblemException` that
routers may raise, and a JSON-response builder that sets the
``application/problem+json`` content type.
"""

from __future__ import annotations

from fastapi import Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

PROBLEM_CONTENT_TYPE = "application/problem+json"


class Problem(BaseModel):
    """RFC 7807 problem details.

    Attributes mirror the standard members. ``type`` defaults to ``about:blank``
    per the spec when no specific type URI applies.
    """

    type: str = "about:blank"
    title: str
    status: int
    detail: str | None = None


class ProblemException(Exception):
    """Exception carrying RFC 7807 problem details.

    Raise this from routers/services to produce an ``application/problem+json``
    error response with the given status code.
    """

    def __init__(
        self,
        *,
        status: int,
        title: str,
        detail: str | None = None,
        type: str = "about:blank",
    ) -> None:
        self.problem = Problem(type=type, title=title, status=status, detail=detail)
        super().__init__(detail or title)


def problem_response(problem: Problem) -> JSONResponse:
    """Build a :class:`JSONResponse` for a :class:`Problem`."""
    return JSONResponse(
        status_code=problem.status,
        content=problem.model_dump(),
        media_type=PROBLEM_CONTENT_TYPE,
    )


async def problem_exception_handler(_request: Request, exc: ProblemException) -> JSONResponse:
    """FastAPI handler for :class:`ProblemException`."""
    return problem_response(exc.problem)

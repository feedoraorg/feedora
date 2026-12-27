# SPDX-License-Identifier: AGPL-3.0-only

"""Errors as RFC 9457 problem details, with a stable `code` the frontend maps to
its own message. `detail` is the English fallback."""

from collections.abc import Mapping
from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel
from starlette.exceptions import HTTPException

from feedora.core.disk import is_disk_full

MEDIA_TYPE = "application/problem+json"


class Problem(Exception):
    """Raised by a route to answer with a problem, e.g.
    `Problem(409, "source_exists", "This feed is already a source.")`.
    `said` is another service's own words about it, such as an AI provider's
    reason for a refusal, which the frontend quotes untranslated. `site` is the
    id of the supported site a refused address is on (sources/supported.py),
    whose own forms the frontend then says."""

    def __init__(
        self,
        status: int,
        code: str,
        detail: str,
        headers: Mapping[str, str] | None = None,
        said: str | None = None,
        site: str | None = None,
    ) -> None:
        super().__init__(detail)
        self.status = status
        self.code = code
        self.detail = detail
        self.headers = headers
        self.said = said
        self.site = site

    def fields(self) -> dict[str, str]:
        """The problem's code, detail and `said`, if any, as a stream's
        `error` event carries them."""
        said = {"said": self.said} if self.said else {}
        return {"code": self.code, "detail": self.detail, **said}


def internal_error(error: BaseException) -> Problem:
    """The answer to an unexpected error, which is in the log. Only a full disk
    is named: the user can do something about it."""
    if is_disk_full(error):
        return Problem(507, "disk_full", "The disk is full.")
    return Problem(500, "internal_error", "The server failed to handle this request.")


# The problem that a call in the background ended with, as a route says it later.
class CallError(BaseModel):
    code: str
    detail: str
    # The provider's own words about it, if any.
    said: str | None = None

    @classmethod
    def of(cls, problem: Problem) -> "CallError":
        return cls(code=problem.code, detail=problem.detail, said=problem.said)


class ProblemDetails(BaseModel):
    title: str
    status: int
    code: str
    detail: str
    said: str | None = None
    site: str | None = None


# Declared for every route. Inline: a `model` would also list it under
# application/json. It also keeps FastAPI from documenting its own 422 shape.
RESPONSES: dict[int | str, dict[str, Any]] = {
    "default": {
        "description": "Problem details",
        "content": {MEDIA_TYPE: {"schema": ProblemDetails.model_json_schema()}},
    }
}
# A request the API refuses by its rules. The frontend's message for it is
# general, so `said` gives the English detail: the fields and rules broken.
VALIDATION = "validation_error"
# Statuses that never carry a body.
NO_BODY = (204, 304)


def install(app: FastAPI, error_headers: Mapping[str, str]) -> None:
    """`error_headers` go on 500s, which Starlette answers outside the app's
    middleware."""

    async def handle(request: Request, exc: Exception) -> Response:
        return _handle(exc, error_headers)

    for exception in (Problem, HTTPException, RequestValidationError, Exception):
        app.add_exception_handler(exception, handle)


def _handle(exc: Exception, error_headers: Mapping[str, str]) -> Response:
    headers = said = site = None
    if isinstance(exc, Problem):
        status, code, detail, headers = exc.status, exc.code, exc.detail, exc.headers
        said = exc.said or (detail if code == VALIDATION else None)
        site = exc.site
    elif isinstance(exc, HTTPException):
        status, headers = exc.status_code, exc.headers
        if status in NO_BODY:
            return Response(status_code=status, headers=headers)
        # not_found, method_not_allowed, ...
        code = _title(status).lower().replace(" ", "_")
        detail = exc.detail if isinstance(exc.detail, str) else _title(status)
    elif isinstance(exc, RequestValidationError):
        status, code = 422, VALIDATION
        detail = "; ".join(
            f"{'.'.join(map(str, error['loc']))}: {error['msg']}"
            for error in exc.errors()
        )
        said = detail
    else:
        # Starlette still raises it after this answer, so it is logged.
        problem, headers = internal_error(exc), error_headers
        status, code, detail = problem.status, problem.code, problem.detail
    body = ProblemDetails(
        title=_title(status),
        status=status,
        code=code,
        detail=detail,
        said=said,
        site=site,
    )
    return JSONResponse(
        body.model_dump(exclude_none=True),
        status_code=status,
        headers=headers,
        media_type=MEDIA_TYPE,
    )


def _title(status: int) -> str:
    try:
        return HTTPStatus(status).phrase
    except ValueError:
        return f"HTTP {status}"

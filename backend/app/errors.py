"""Structured (RFC 7807-style) error responses."""

import logging
from http import HTTPStatus

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.campaigns.service import CampaignError
from app.core.policy import PermissionDenied
from app.registry.service import RegistrationError

log = logging.getLogger(__name__)


def problem(status: int, title: str, detail: object, type_: str = "about:blank") -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={"type": type_, "title": title, "status": status, "detail": detail},
        media_type="application/problem+json",
    )


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        try:
            title = HTTPStatus(exc.status_code).phrase
        except ValueError:
            title = "HTTP error"
        return problem(exc.status_code, title, exc.detail)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        errors = [{"loc": e["loc"], "msg": e["msg"]} for e in exc.errors()]
        return problem(422, "Validation error", errors, "validation_error")

    @app.exception_handler(PermissionDenied)
    async def _denied(_: Request, exc: PermissionDenied) -> JSONResponse:
        return problem(403, "Permission denied", str(exc), "permission_denied")

    @app.exception_handler(CampaignError)
    async def _campaign(_: Request, exc: CampaignError) -> JSONResponse:
        return problem(exc.status, "Campaign error", str(exc), exc.code)

    @app.exception_handler(RegistrationError)
    async def _registration(_: Request, exc: RegistrationError) -> JSONResponse:
        return problem(409, "Registration refused", str(exc), exc.code)

    @app.exception_handler(Exception)
    async def _unhandled(_: Request, exc: Exception) -> JSONResponse:
        log.error("Unhandled error: %s", type(exc).__name__)
        return problem(500, "Internal server error", "An unexpected error occurred.")

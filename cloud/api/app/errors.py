"""Typed API errors and the single error-response envelope.

Every error the API emits has the same shape::

    {"error": {"code": "NOT_FOUND", "message": "...", "details": null}}

Details never echo raw request bodies or secrets.
"""

import logging
from typing import Any

import asyncpg
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.db import DatabaseUnavailable
from app.security.hmac import DispatchAuthError
from app.tools.errors import ToolExecutionError

logger = logging.getLogger("blitz.api")


class ErrorCode:
    UNAUTHORIZED = "UNAUTHORIZED"
    FORBIDDEN = "FORBIDDEN"
    NOT_FOUND = "NOT_FOUND"
    VALIDATION_ERROR = "VALIDATION_ERROR"
    CONFLICT = "CONFLICT"
    RATE_LIMITED = "RATE_LIMITED"
    PAYLOAD_TOO_LARGE = "PAYLOAD_TOO_LARGE"
    METHOD_NOT_ALLOWED = "METHOD_NOT_ALLOWED"
    DATABASE_UNAVAILABLE = "DATABASE_UNAVAILABLE"
    SERVICE_UNAVAILABLE = "SERVICE_UNAVAILABLE"
    PROVIDER_UNAVAILABLE = "PROVIDER_UNAVAILABLE"
    PROVIDER_RATE_LIMITED = "PROVIDER_RATE_LIMITED"
    PROVIDER_TIMEOUT = "PROVIDER_TIMEOUT"
    PROVIDER_INVALID_RESPONSE = "PROVIDER_INVALID_RESPONSE"
    CONTEXT_TOO_LARGE = "CONTEXT_TOO_LARGE"
    QUOTA_EXCEEDED = "QUOTA_EXCEEDED"
    INTERNAL_ERROR = "INTERNAL_ERROR"


_DEFAULT_CODES = {
    400: ErrorCode.VALIDATION_ERROR,
    401: ErrorCode.UNAUTHORIZED,
    403: ErrorCode.FORBIDDEN,
    404: ErrorCode.NOT_FOUND,
    405: ErrorCode.METHOD_NOT_ALLOWED,
    409: ErrorCode.CONFLICT,
    413: ErrorCode.PAYLOAD_TOO_LARGE,
    429: ErrorCode.RATE_LIMITED,
    502: ErrorCode.PROVIDER_INVALID_RESPONSE,
    503: ErrorCode.DATABASE_UNAVAILABLE,
    504: ErrorCode.PROVIDER_TIMEOUT,
}


class ApiError(StarletteHTTPException):
    """An HTTP error with an application error code."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        details: list[dict[str, Any]] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(status_code=status_code, detail=message, headers=headers)
        self.code = code
        self.details = details


def error_response(
    status_code: int,
    code: str,
    message: str,
    details: list[dict[str, Any]] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"error": {"code": code, "message": message, "details": details}},
        headers=headers,
    )


def not_found(resource: str) -> ApiError:
    """Same response whether the row is missing or owned by another user."""
    return ApiError(404, ErrorCode.NOT_FOUND, f"{resource} not found")


async def http_exception_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    if isinstance(exc, ApiError):
        code, details = exc.code, exc.details
    else:
        code, details = _DEFAULT_CODES.get(exc.status_code, "HTTP_ERROR"), None
    message = exc.detail if isinstance(exc.detail, str) else "Request failed"
    return error_response(exc.status_code, code, message, details, exc.headers)


async def validation_exception_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    # Only location, type and message: never the rejected input value.
    details = [
        {
            "loc": list(error.get("loc", [])),
            "type": error.get("type", ""),
            "msg": error.get("msg", ""),
        }
        for error in exc.errors()
    ]
    return error_response(422, ErrorCode.VALIDATION_ERROR, "Request validation failed", details)


async def database_unavailable_handler(request: Request, exc: DatabaseUnavailable) -> JSONResponse:
    logger.warning("database unavailable request_id=%s", getattr(request.state, "request_id", None))
    return error_response(
        503,
        ErrorCode.DATABASE_UNAVAILABLE,
        "Database is temporarily unavailable",
        headers={"Retry-After": "5"},
    )


async def unique_violation_handler(
    request: Request, exc: asyncpg.UniqueViolationError
) -> JSONResponse:
    # Constraint details can contain column values; do not log or return them.
    logger.warning(
        "unique violation request_id=%s constraint=%s",
        getattr(request.state, "request_id", None),
        exc.constraint_name,
    )
    return error_response(409, ErrorCode.CONFLICT, "Resource already exists")


async def tool_execution_error_handler(request: Request, exc: ToolExecutionError) -> JSONResponse:
    return error_response(exc.http_status, exc.code.value, exc.message, exc.details)


async def dispatch_auth_error_handler(request: Request, exc: DispatchAuthError) -> JSONResponse:
    return error_response(exc.status, exc.code, exc.message)


async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    request_id = getattr(request.state, "request_id", None)
    if isinstance(exc, asyncpg.PostgresError):
        # Server error messages can embed row values: log only type and code.
        logger.error(
            "unhandled database error request_id=%s type=%s sqlstate=%s",
            request_id,
            type(exc).__name__,
            exc.sqlstate,
        )
    else:
        logger.exception("unhandled error request_id=%s", request_id)
    return error_response(500, ErrorCode.INTERNAL_ERROR, "An unexpected error occurred")


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(StarletteHTTPException, http_exception_handler)
    app.add_exception_handler(RequestValidationError, validation_exception_handler)
    app.add_exception_handler(DatabaseUnavailable, database_unavailable_handler)
    app.add_exception_handler(asyncpg.UniqueViolationError, unique_violation_handler)
    app.add_exception_handler(ToolExecutionError, tool_execution_error_handler)
    app.add_exception_handler(DispatchAuthError, dispatch_auth_error_handler)
    app.add_exception_handler(Exception, unhandled_exception_handler)

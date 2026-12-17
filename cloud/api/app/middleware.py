"""HTTP middleware: request correlation/logging and body-size limits.

Logging policy: method, path, status, duration and request id only. Bodies,
tokens, credentials and message/memory contents are never logged.
"""

import logging
import time
import uuid

from fastapi import FastAPI, Request, Response

from app.errors import ErrorCode, error_response

logger = logging.getLogger("blitz.request")

DEFAULT_MAX_BODY_BYTES = 1_048_576


def register_middlewares(app: FastAPI) -> None:
    @app.middleware("http")
    async def limit_body_size(request: Request, call_next):
        max_bytes = getattr(request.app.state, "max_request_body_bytes", DEFAULT_MAX_BODY_BYTES)
        content_length = request.headers.get("content-length")
        if content_length is not None:
            try:
                declared = int(content_length)
            except ValueError:
                return error_response(
                    400, ErrorCode.VALIDATION_ERROR, "Invalid Content-Length header"
                )
            if declared > max_bytes:
                return error_response(413, ErrorCode.PAYLOAD_TOO_LARGE, "Request body too large")
        elif request.method in {"POST", "PUT", "PATCH"}:
            body = await request.body()
            if len(body) > max_bytes:
                return error_response(413, ErrorCode.PAYLOAD_TOO_LARGE, "Request body too large")
        return await call_next(request)

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        request_id = uuid.uuid4().hex
        request.state.request_id = request_id
        started = time.perf_counter()
        try:
            response: Response = await call_next(request)
        except Exception:
            duration_ms = (time.perf_counter() - started) * 1000
            logger.info(
                "http_request request_id=%s method=%s path=%s status=500 duration_ms=%.1f",
                request_id,
                request.method,
                request.url.path,
                duration_ms,
            )
            raise
        duration_ms = (time.perf_counter() - started) * 1000
        logger.info(
            "http_request request_id=%s method=%s path=%s status=%s duration_ms=%.1f",
            request_id,
            request.method,
            request.url.path,
            response.status_code,
            duration_ms,
        )
        response.headers["X-Request-ID"] = request_id
        return response
